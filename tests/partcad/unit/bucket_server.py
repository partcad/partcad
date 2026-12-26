#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Google's and Azure's object stores, and whoever gives a token for them, in Python: for the tests of 'cacheBucket'.

As much as the cache asks of them, over a real socket: 'GET', 'HEAD' and 'PUT' of an object with a bearer token, each
store's own answer for one that is not there, and Azure's refusal of a request without the headers its API is asked with.
And the two metadata services and the two token endpoints a token comes from. What S3 is, `s3_server.py` has.
"""

import json
import threading
from contextlib import contextmanager

from flask import Flask, Response, request
from werkzeug.serving import make_server

NO_SUCH_KEY = '<?xml version="1.0"?><Error><Code>NoSuchKey</Code></Error>'
BLOB_NOT_FOUND = '<?xml version="1.0"?><Error><Code>BlobNotFound</Code></Error>'


class Bucket:
    """What a store holds and was asked, and who gives tokens for it."""

    def __init__(self):
        self.objects = {}
        self.requests = []
        # The tokens that are taken; None takes any.
        self.tokens = None
        # What is answered in place of the truth, a status at a time.
        self.instead = []
        # What whoever gives tokens was asked, and what they answer.
        self.asked = []
        self.answers = {}
        self.url = ""

    def app(self) -> Flask:
        app = Flask(__name__)

        @app.route("/token/<who>", methods=["GET", "POST"])
        @app.route("/token/<who>/<path:rest>", methods=["GET", "POST"])
        def token(who, rest=""):
            sent = {**request.args.to_dict(), **request.form.to_dict()}
            self.asked.append((who, rest, sent, dict(request.headers)))
            answer = self.answers.get(who)
            if answer is None:
                return Response('{"error": "invalid_grant", "error_description": "secret-in-it"}', status=400)
            return Response(answer(sent) if callable(answer) else answer, mimetype="application/json")

        @app.route("/<path:name>", methods=["PUT", "GET", "HEAD"])
        def an_object(name):
            azure = "x-ms-version" in request.headers
            self.requests.append((request.method, name))
            if self.instead:
                return Response(status=self.instead.pop(0))
            scheme, _, given = request.headers.get("Authorization", "").partition(" ")
            if scheme != "Bearer" or (self.tokens is not None and given not in self.tokens):
                return Response(status=401)
            if request.method == "PUT":
                if azure and request.headers.get("x-ms-blob-type") != "BlockBlob":
                    return Response(status=400)
                self.objects[name] = request.get_data()
                return Response(status=201 if azure else 200)
            if name not in self.objects:
                return Response(BLOB_NOT_FOUND if azure else NO_SUCH_KEY, status=404, mimetype="application/xml")
            return Response(self.objects[name], mimetype="application/octet-stream")

        return app


@contextmanager
def serve_bucket():
    bucket = Bucket()
    server = make_server("127.0.0.1", 0, bucket.app(), threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    bucket.url = "http://127.0.0.1:%d" % server.server_port
    try:
        yield bucket
    finally:
        server.shutdown()
        thread.join(timeout=10)


def a_token(token, **more):
    """An OAuth answer with ``token`` in it, good for an hour unless it says otherwise."""
    return json.dumps({"access_token": token, "token_type": "Bearer", "expires_in": 3600, **more})
