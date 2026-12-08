"""Start Eve and initialize the local MySQL schema before serving it."""

import argparse
import os

import uvicorn

from database import AssessmentStore
from main import app


def parse_args():
    parser = argparse.ArgumentParser(description="Run Eve on localhost.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8002)
    return parser.parse_args()


def main():
    args = parse_args()
    store = AssessmentStore()
    store.create_tables()
    app.state.store = store

    print(f"Starting Eve at http://{args.host}:{args.port}/dashboard/")
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
