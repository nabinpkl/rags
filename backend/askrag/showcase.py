"""`just showcase`: choose the recorded runs the site replays once the day's
live budget is spent (D11, §4c decision 3).

    just showcase                  the latest runs; `*` marks the replay pool
    just showcase mark <run_id>    add one to the pool
    just showcase unmark <run_id>  take it out

A marked run is shown whole, its question included, so mark questions you asked
yourself and never a visitor's.

Works on the traces.db this process is configured with; `just deploy-showcase`
runs the same command inside the api container, on the site's own runs.
"""

import argparse
import sys

from askrag import traces
from askrag.config import Settings, get_settings

_LIST_LIMIT = 20


class NotReplayableError(Exception):
    """The run has nothing to show a visitor in place of a live answer."""


def _why_not_replayable(run: traces.Run) -> str | None:
    if not run.answer_text.strip():
        # How loop.py records a turn that died partway, too.
        return "it has no answer"
    if run.tool_calls and not any(call.ok for call in run.tool_calls):
        return "every step of it failed"
    return None


def mark(run_id: str, *, settings: Settings) -> None:
    run = traces.get_run(run_id, settings=settings)
    if run is None:
        raise traces.UnknownRunError(run_id)
    problem = _why_not_replayable(run)
    if problem is not None:
        raise NotReplayableError(f"run {run_id} cannot be replayed: {problem}")
    traces.set_showcase(run_id, True, settings=settings)


def unmark(run_id: str, *, settings: Settings) -> None:
    traces.set_showcase(run_id, False, settings=settings)


def _print_runs(settings: Settings) -> None:
    for run in traces.recent_runs(_LIST_LIMIT, settings=settings):
        steps_ok = sum(call.ok for call in run.tool_calls)
        answer = " ".join(run.answer_text.split())[:100] or "(no answer)"
        print(
            f"{'*' if run.showcase else ' '} {run.run_id}  {run.created_at[:16]} UTC  "
            f"{steps_ok}/{len(run.tool_calls)} steps ok  ${run.cost_usd:.4f}\n"
            f"    Q: {' '.join(run.question.split())[:100]}\n"
            f"    A: {answer}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("list", help="the latest runs (default)")
    for name in ("mark", "unmark"):
        commands.add_parser(name).add_argument("run_id")
    args = parser.parse_args(argv)

    settings = get_settings()
    try:
        if args.command == "mark":
            mark(args.run_id, settings=settings)
        elif args.command == "unmark":
            unmark(args.run_id, settings=settings)
        else:
            _print_runs(settings)
            return 0
    except (NotReplayableError, traces.UnknownRunError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"{len(traces.get_showcase_traces(settings=settings))} run(s) in the replay pool")
    return 0


if __name__ == "__main__":
    sys.exit(main())
