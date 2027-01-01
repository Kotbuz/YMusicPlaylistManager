import sys

if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--self-test':
        from app.build_check import run_check
        raise SystemExit(run_check(sys.argv[2]))
    from app.main import main
    raise SystemExit(main())
