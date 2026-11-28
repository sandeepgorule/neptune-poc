"""One place to open a Gremlin connection, either to local Docker or to real Neptune.

Local (default):    ws://localhost:8182/gremlin
Real Neptune:       set NEPTUNE_ENDPOINT=<cluster-endpoint>  (and NEPTUNE_IAM=1 if IAM auth is on)

The same traversal code runs against both. That's the point of the POC.
"""
import os

from gremlin_python.driver.driver_remote_connection import DriverRemoteConnection
from gremlin_python.process.anonymous_traversal import traversal


def _neptune_iam_headers(host: str, port: int, region: str) -> dict:
    """SigV4-sign the WebSocket handshake. Only used for real Neptune with IAM auth enabled."""
    import boto3
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest

    creds = boto3.Session().get_credentials()
    req = AWSRequest(method="GET", url=f"https://{host}:{port}/gremlin", data=None)
    SigV4Auth(creds, "neptune-db", region).add_auth(req)
    return dict(req.headers.items())


def connect():
    """Return (g, connection). Call connection.close() when finished."""
    endpoint = os.getenv("NEPTUNE_ENDPOINT")
    port = int(os.getenv("NEPTUNE_PORT", "8182"))

    if not endpoint:  # Local Docker
        url, headers = f"ws://localhost:{port}/gremlin", {}
    else:  # Real Neptune: TLS is mandatory
        url = f"wss://{endpoint}:{port}/gremlin"
        headers = {}
        if os.getenv("NEPTUNE_IAM") == "1":
            region = os.getenv("AWS_REGION", "us-east-1")
            headers = _neptune_iam_headers(endpoint, port, region)

    conn = DriverRemoteConnection(url, "g", headers=headers or None)
    return traversal().with_remote(conn), conn
