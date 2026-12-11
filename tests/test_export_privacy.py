import io
import zipfile
from pathlib import Path

import yaml

from onboardiq.privacy import mask_samples
from onboardiq.session import ReviewSession

EXAMPLE = Path(__file__).parent.parent / "examples" / "export_register_titles_totals.xlsx"


def test_pii_is_masked_before_llm():
    assert mask_samples("Email", ["priya.sharma@patel.in"], {"email": 1.0}) == ["p***@patel.in"]
    assert mask_samples("Mobile", ["98290 12345"], {"phone_in": 1.0})[0].endswith("45")
    assert "XXXX" in mask_samples("GSTIN", ["08AAPFU0939F1ZV"], {"gstin": 1.0})[0]
    assert mask_samples("Contact Name", ["Priya Sharma"], {}) == ["P. S."]
    assert mask_samples("Buyer Name", ["Gulf Stone FZE"], {}) == ["Gulf Stone FZE"]  # companies are not people


def test_dbt_bundle_has_tests_lineage_and_contract():
    s = ReviewSession.start(EXAMPLE, "export_manifest", customer="shree-stone")
    s.approve_all()
    data, name, _ = s.export_bytes("dbt")
    z = zipfile.ZipFile(io.BytesIO(data))
    sch = yaml.safe_load(z.read("models/staging/schema.yml"))
    cols = {c["name"]: c for c in sch["models"][0]["columns"]}
    assert "not_null" in cols["invoice_no"]["data_tests"]
    assert {"accepted_values": {"values": ["MT", "SQM", "SQFT", "KG", "PCS", "CBM"]}} in cols["unit"]["data_tests"]
    assert cols["invoice_date"]["meta"]["onboardiq"]["source_column"]  # lineage back to the customer's column
    contract = yaml.safe_load(z.read("contracts/export_manifest.contract.yaml"))
    assert contract["kind"] == "DataContract"
    assert "cast(invoice_date as date)" in z.read("models/staging/stg_export_manifest.sql").decode()


def test_session_audit_and_undo():
    s = ReviewSession.start(EXAMPLE, "export_manifest")
    card = s.result.mapping_cards()[0]
    s.decide(card.id, "reject")
    assert s.audit[-1]["action"] == "reject"
    assert s.undo()
    assert s.result.mapping_cards()[0].status != "rejected"


def test_customer_columns_mask_individuals_keep_businesses():
    from onboardiq.privacy import mask_samples

    out = mask_samples("CUSTOMER", ["REVATHY LOGANATHAN", "MANGALAM SHOP", "Hamburg Naturstein GmbH"], {})
    assert out == ["R. L.", "MANGALAM SHOP", "Hamburg Naturstein GmbH"]
    assert mask_samples("Style", ["MEN5004"], {}) == ["MEN5004"]  # not a name column: untouched
