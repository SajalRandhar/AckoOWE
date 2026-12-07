"""Demo KYC service (bundled for OWE_DEMO=1). Writes central_kyc_prod.kyc_request."""
from enum import Enum


class KycStatus(str, Enum):
    CREATED = "CREATED"
    INITIATED = "INITIATED"                  # customer redirected to the provider
    SUCCESS = "SUCCESS"                      # provider match_score >= 0.8: KYC complete
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"      # identity matched, document pending: NOT complete
    VERIFICATION_PENDING = "VERIFICATION_PENDING"
    FAILED = "FAILED"
    REJECTED = "REJECTED"                    # ops rejected after manual review


TABLE = "kyc_request"


def on_provider_callback(req, payload):
    if payload.get("timeout"):
        req.status = KycStatus.VERIFICATION_PENDING
    elif payload.get("match_score", 0) >= 0.8 and payload.get("documents_ok"):
        req.status = KycStatus.SUCCESS
        publish("kyc.verified", reference_id=req.reference_id)
    elif payload.get("match_score", 0) >= 0.8:
        req.status = KycStatus.PARTIAL_SUCCESS
    else:
        req.status = KycStatus.FAILED
    req.updated_on = payload["at"]
    save(TABLE, req)


def publish(topic, **kw):
    ...


def save(table, row):
    ...
