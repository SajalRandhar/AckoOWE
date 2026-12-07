// Demo auto checkout KYC step (bundled for OWE_DEMO=1).
import { analytics } from "../analytics";

export function KycStep({ proposal }) {
  const onStatus = (status) => {
    analytics.track("autobuy_kyc_status", { kyc_status: status, proposal_id: proposal.id });
    if (status === "SUCCESS") analytics.track("tap_btn_checkout_cta", { step: "kyc_done" });
  };
  const onError = (e) => analytics.track("error_triggered_on_cta", { cta: "kyc_verify", code: e.code });
  return null;
}
