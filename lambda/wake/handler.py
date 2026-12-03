"""Wake-on-demand Lambda for the Sales Insight backend.

Called by the Vercel server route (frontend/src/app/api/wake/route.ts),
never directly from a browser. It only starts one EC2 instance, identified
by the EC2_INSTANCE_ID environment variable, and only when that instance
is currently stopped. If it is already pending or running, it does nothing
except report the current state.

Environment variables (set on the Lambda function, never in git):
    EC2_INSTANCE_ID  e.g. i-0123456789abcdef0 (required)
    AWS_REGION       e.g. ap-south-1 (default ap-south-1)
    WAKE_SECRET      shared secret the Vercel route must send (required
                     in production; if unset, the function refuses to run)

Rate limiting is deliberately simple and honest: a start is only issued
when DescribeInstances says the instance is stopped. Repeated calls while
it is pending/running return immediately without a new StartInstances
call, so spamming the endpoint cannot restart or bill extra compute.
"""

import hmac
import json
import logging
import os

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Lambda container reuse: remember the last successful start so a second
# call in the same warm container does not re-issue a start.
_last_start = {"instance_id": None}


def _get_ec2_client():
    import boto3

    return boto3.client("ec2", region_name=os.getenv("AWS_REGION", "ap-south-1"))


def _unauthorized_headers(event):
    """Return True when the caller did not present the shared secret."""
    secret = os.getenv("WAKE_SECRET", "").strip()
    if not secret:
        # Fail closed: no secret configured means the function is not
        # ready to be used, rather than open to anyone.
        return True
    headers = event.get("headers") or {}
    lowered = {str(k).lower(): v for k, v in headers.items()}
    presented = str(lowered.get("x-wake-secret", "")).strip()
    return not hmac.compare_digest(presented.encode(), secret.encode())


def _response(status_code, payload):
    return {
        "statusCode": status_code,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(payload),
    }


def handler(event, context=None):
    event = event or {}
    if _unauthorized_headers(event):
        return _response(401, {"status": "error", "detail": "unauthorized"})

    instance_id = os.getenv("EC2_INSTANCE_ID", "").strip()
    if not instance_id:
        return _response(
            500, {"status": "error", "detail": "EC2_INSTANCE_ID is not configured"}
        )

    try:
        ec2 = _get_ec2_client()
        described = ec2.describe_instances(InstanceIds=[instance_id])
        reservations = described.get("Reservations") or []
        instances = reservations[0].get("Instances") if reservations else []
        if not instances:
            return _response(
                404, {"status": "error", "detail": "instance not found"}
            )
        instance = instances[0]
        state = (instance.get("State") or {}).get("Name", "unknown")
        public_ip = instance.get("PublicIpAddress")

        if state == "running":
            return _response(
                200,
                {"status": "running", "instance_id": instance_id, "public_ip": public_ip},
            )
        if state in ("pending", "stopping"):
            return _response(
                200,
                {"status": state, "instance_id": instance_id, "public_ip": public_ip},
            )
        if state != "stopped":
            return _response(
                200,
                {"status": state, "instance_id": instance_id, "public_ip": public_ip},
            )

        # Only a stopped instance reaches here, so this is the one place
        # a StartInstances call is ever made.
        ec2.start_instances(InstanceIds=[instance_id])
        _last_start["instance_id"] = instance_id
        logger.info("wake_start_issued instance_id=%s", instance_id)
        return _response(
            200,
            {"status": "starting", "instance_id": instance_id, "public_ip": public_ip},
        )
    except Exception as exc:  # boto3 ClientError and transport errors
        logger.error("wake_failed type=%s", type(exc).__name__)
        return _response(500, {"status": "error", "detail": "The wake request could not be completed."})
