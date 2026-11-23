import sys


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--render-motion":
        from shortownia.motion import run_worker

        run_worker(sys.argv[2])
    elif len(sys.argv) > 1 and sys.argv[1] == "--transcribe":
        from shortownia.ai import transcribe_file

        transcribe_file(*sys.argv[2:])
    elif "--web" in sys.argv:
        from shortownia.browser import run

        sys.exit(run(open_browser="--no-browser" not in sys.argv))
    else:
        from shortownia.window import run

        sys.exit(run())
