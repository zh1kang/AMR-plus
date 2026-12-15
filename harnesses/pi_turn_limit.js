// Pi extension loaded by the `pi` preset (cli_agents.py) with `-e`. Pi has no turn limit of its own.
// After AMR_PI_STEP_LIMIT turns that called tools, every further tool call is refused with a request for the final
// answer. A worker that keeps calling tools for AMR_PI_GRACE_TURNS more turns is stopped, and AMR_PI_LIMIT_MARKER is
// written so the adapter reports a turn limit rather than a cancelled run.
import { writeFileSync } from "node:fs";

export default function (pi) {
  const limit = Number(process.env.AMR_PI_STEP_LIMIT || 0);
  const grace = Number(process.env.AMR_PI_GRACE_TURNS || 2);
  const marker = process.env.AMR_PI_LIMIT_MARKER;
  if (!(limit > 0)) return;
  let toolTurns = 0;

  pi.on("tool_call", async () => {
    if (toolTurns >= limit) {
      return { block: true, reason: `Turn limit of ${limit} reached. Do not call tools; reply now with only the final answer in the format the task requires.` };
    }
  });

  pi.on("turn_end", async (event, ctx) => {
    const content = (event.message && event.message.content) || [];
    if (!content.some((block) => block && block.type === "toolCall")) return;
    toolTurns += 1;
    if (toolTurns >= limit + grace) {
      if (marker) writeFileSync(marker, String(toolTurns));
      ctx.abort();
    }
  });
}
