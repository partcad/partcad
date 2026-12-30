#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Writes `partcad-server/values.schema.json`: the chart's own values by hand, and `config:` from the server's schema.

So that a key misspelt under `config:` is refused by `helm install`, by its name, and not by a pod that never starts. The
server's schema is the one copy of it; run this from the repository's root after a change to either::

    poetry run python server/helm/values_schema.py
"""

import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
SCHEMA = HERE.parents[1] / "src" / "partcad_utils" / "schema" / "server.schema.json"
WRITTEN = HERE / "partcad-server" / "values.schema.json"

TEXT = {"type": "string"}
TEXTS = {"type": "array", "items": TEXT}
MAP = {"type": "object"}
FLAG = {"type": "boolean"}
LIST = {"type": "array", "items": MAP}


def _object(**properties):
    return {"type": "object", "additionalProperties": False, "properties": properties}


def values_schema() -> dict:
    server = json.loads(SCHEMA.read_text(encoding="utf-8"))
    config = {key: value for key, value in server.items() if key not in ("$schema", "$id", "$defs", "title")}
    listener = server["properties"]["listen"]["items"]["properties"]
    env = {"type": "object", "propertyNames": {"pattern": "^PC_"}, "additionalProperties": {"type": "string"}}
    values = _object(
        global_=MAP,
        hostnames=TEXTS,
        auth={**listener["auth"], "minItems": 1},
        trustedProxies=listener["trustedProxies"],
        config=config,
        existingSecret=_object(name=TEXT, tokensKey=TEXT, partcadConfigKey=TEXT),
        firstToken=_object(acceptInLog=FLAG),
        tls=_object(existingSecret=TEXT),
        env=env,
        extraEnv=LIST,
        extraEnvFrom=LIST,
        remoteSandbox=_object(url=TEXT, existingSecret=TEXT, tokenKey=TEXT),
        persistence=_object(
            enabled=FLAG, size=TEXT, storageClass=TEXT, accessModes=TEXTS, annotations=MAP, existingClaim=TEXT
        ),
        image=_object(repository=TEXT, tag=TEXT, pullPolicy={"enum": ["Always", "IfNotPresent", "Never"]}),
        imagePullSecrets=LIST,
        nameOverride=TEXT,
        fullnameOverride=TEXT,
        service=_object(
            type={"enum": ["ClusterIP", "NodePort", "LoadBalancer"]},
            port={"type": "integer", "minimum": 1, "maximum": 65535},
            annotations=MAP,
            loadBalancerSourceRanges=TEXTS,
            externalTrafficPolicy={"enum": ["", "Cluster", "Local"]},
        ),
        extraObjects={"type": "array", "items": {"type": "object", "required": ["apiVersion", "kind", "metadata"]}},
        serviceAccount=_object(create=FLAG, name=TEXT, annotations=MAP),
        shutdownGrace={"type": "integer", "minimum": 0},
        replicas={"type": "integer", "minimum": 1},
        onePerNode=FLAG,
        ingress=_object(enabled=FLAG, className=TEXT, annotations=MAP, tlsSecret=TEXT),
        httpRoute=_object(enabled=FLAG, annotations=MAP, parentRefs=LIST, timeout=TEXT),
        networkPolicy=_object(**{"enabled": FLAG, "from": LIST, "egress": LIST}),
        resources=MAP,
        runtimeClassName=TEXT,
        nodeSelector=MAP,
        tolerations=LIST,
        affinity=MAP,
        podAnnotations=MAP,
        podLabels=MAP,
        priorityClassName=TEXT,
    )
    # What Helm itself puts among a chart's values.
    values["properties"]["global"] = values["properties"].pop("global_")
    return {
        "$schema": server["$schema"],
        "title": "Values of the partcad-server chart",
        "description": "Written by server/helm/values_schema.py: do not edit.",
        **values,
        "$defs": server["$defs"],
    }


def rendered() -> str:
    return json.dumps(values_schema(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    WRITTEN.write_text(rendered(), encoding="utf-8")
