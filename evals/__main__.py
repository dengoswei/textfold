"""python3 -m evals <bench> ...: ask (the Ask bench), profile (what the model calls cost), qasper (an eval set from QASPER)."""
import sys

USAGE = """python3 -m evals ask run|report|compare ...     the Ask bench (evals/ask.py)
python3 -m evals profile summary|plan ...         model calls profiled, or planned for a document (evals/profile.py)
python3 -m evals qasper ...                       an Ask eval set made from QASPER (evals/qasper.py)"""


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("ask", "profile", "qasper"):
        raise SystemExit(USAGE)
    bench, argv = sys.argv[1], sys.argv[2:]
    if bench == "ask":
        from .ask import main as run
    elif bench == "profile":
        from .profile import main as run
    else:
        from .qasper import main as run
    run(argv)


if __name__ == "__main__":
    main()
