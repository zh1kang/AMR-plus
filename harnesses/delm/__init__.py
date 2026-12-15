"""DeLM board for localization workers, ported from DeLM.

Source: https://github.com/yuzhenmao/DeLM at commit 66617616e708758f91624e5cc03659732b82f6a6 (2026-10-08),
"Decentralized Multi-Agent Systems with Shared Context" (Mao et al., arXiv:2606.10662). MIT licensed; see LICENSE.

The board arm (`amr security-scan --board-agents 2|4`) runs two or four workers on the whole task in parallel,
coordinating only through a shared board. Changes from the source:
- shared_context.py: none (DeLM board/shared_context.py).
- protected_board.py: the import of SharedContext is relative (DeLM board/protected_board.py).
- client.py (DeLM board/context_client.py and the dispatch in runtime/containers.py): the worker adapter runs
  `context ACTION ...` on the host directly against the board file (SQLite) instead of over HTTP, so worker
  containers keep --network=none. The file actions (apply, expand, --attach, --only, --id) are removed. The
  validation retry budget is kept, with its state in the board directory per actor. A command for an actor outside
  the roster is refused. Validation, publication request IDs, the wait cap and the output format are unchanged.
- prompts.py (DeLM prompts/prompts_n2.py and prompts_n4.py): DeLM's coordination wording is kept where it applies;
  queue items, startup directions, done summaries and notes are rewritten for read-only localization, and the text
  about writing, measuring, attaching and applying code is removed.
"""
