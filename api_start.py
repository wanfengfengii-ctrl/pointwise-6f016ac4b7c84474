import argparse

from sessions.http import MuseumRequestHandler, initialize_runtime, serve


class ApiHandler(MuseumRequestHandler):
    def _get(self, parts):
        if parts == ["health"]:
            return {"status": "ready"}
        return super()._get(parts)


def main():
    parser = argparse.ArgumentParser(description="科学馆讲解服务")
    parser.add_argument("--host", required=True, choices=("127.0.0.1",))
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--data-dir", required=True)
    args = parser.parse_args()
    with serve(initialize_runtime(args.data_dir), args.port) as server:
        server.RequestHandlerClass = ApiHandler
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    main()
