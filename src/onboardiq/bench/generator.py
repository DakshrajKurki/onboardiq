"""Seeded generator of realistic *messy* Indian business spreadsheets with ground truth.

Each synthetic customer has a stable "style" (header names, date/amount formats, layout quirks), so two
files from the same customer look alike, which is what the mapping-memory experiment needs.

Ground truth per file (JSON): header row, the target field(s) of every source column (or NONE),
and the clean typed values used to score cleaning accuracy.
"""
from __future__ import annotations

import csv
import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from ..validators.india import format_inr, gstin_check_char

# ------------------------------------------------------------------ vocab
STATES = {"08": ("Rajasthan", "3"), "27": ("Maharashtra", "4"), "29": ("Karnataka", "56"), "07": ("Delhi", "11"),
          "24": ("Gujarat", "38"), "33": ("Tamil Nadu", "6"), "09": ("Uttar Pradesh", "2"), "36": ("Telangana", "50")}
CITIES = {"08": ["Jaipur", "Udaipur", "Kishangarh", "Makrana", "Jodhpur"], "27": ["Mumbai", "Pune", "Nagpur"],
          "29": ["Bengaluru", "Mysuru", "Hubballi"], "07": ["New Delhi"], "24": ["Ahmedabad", "Surat", "Rajkot"],
          "33": ["Chennai", "Coimbatore"], "09": ["Noida", "Lucknow", "Agra"], "36": ["Hyderabad"]}
BUYERS = ["Al Noor Building Materials LLC", "Gulf Stone Trading FZE", "Marmo Italia SRL", "Pacific Granite Inc",
          "Dubai Marble House", "Stone Depot Ltd", "Qatar Tiles & Stones WLL", "Nordic Stone AB",
          "Ceylon Builders Pvt Ltd", "Kenya Stone Works", "Saigon Stone Co", "Sydney Pavers Pty Ltd",
          "Riyadh Interiors Est", "London Worktops Ltd", "Hamburg Naturstein GmbH"]
COUNTRIES = ["United Arab Emirates", "Saudi Arabia", "Qatar", "USA", "United Kingdom", "Italy", "Germany",
             "Sri Lanka", "Kenya", "Vietnam", "Australia"]
PORTS = ["Mundra", "Nhava Sheva", "Kandla", "Pipavav", "Chennai"]
PRODUCTS = [("Polished White Makrana Marble Slabs", "68022110", "SQM"), ("Rough Marble Blocks", "25151100", "MT"),
            ("Granite Slabs Polished", "68022390", "SQM"), ("Sandstone Paving Tiles", "68029900", "SQFT"),
            ("Marble Handicraft Items", "68029100", "PCS"), ("Kota Stone Tiles", "68029900", "SQFT"),
            ("Green Marble Blocks", "25151200", "MT")]
IN_COMPANIES = ["Shree Balaji Constructions", "Patel Interiors", "Kumar Builders", "Royal Tiles Gallery",
                "Sai Krupa Developers", "Gupta Stone Traders", "Modern Homes Pvt Ltd", "Arihant Infra",
                "Lakshmi Granites", "Om Sai Marbles", "Sharma & Sons", "Vardhman Estates", "Krishna Decor"]
FIRST = ["Priya", "Rahul", "Ananya", "Vikram", "Sneha", "Arjun", "Kavya", "Rohan", "Isha", "Aditya", "Meera",
         "Karan", "Pooja", "Siddharth", "Neha", "Dev", "Riya", "Aman", "Tanvi", "Nikhil"]
LAST = ["Sharma", "Patel", "Reddy", "Iyer", "Singh", "Gupta", "Nair", "Mehta", "Rao", "Chandawat", "Joshi",
        "Kulkarni", "Das", "Verma", "Khan", "Bose"]
TITLES = ["Founder", "Operations Manager", "Head of Finance", "Procurement Lead", "CTO", "Sales Director",
          "Data Analyst", "Purchase Manager"]

HEADER_VARIANTS = {
    "invoice_no": ["Invoice No", "Inv No.", "INVOICE_NUMBER", "Bill No", "Inv#", "Invoice Ref", "Voucher No", "inv_no", "Invoce No"],
    "invoice_date": ["Invoice Date", "Inv Dt", "Date", "Bill Date", "invoice_date", "Dated", "Tarikh", "Date of Invoice", "Invoice Dt."],
    "buyer_name": ["Buyer", "Consignee", "Party Name", "Customer", "Importer Name", "Buyer Name", "Grahak", "Client"],
    "destination_country": ["Country", "Destination", "Dest. Country", "Desh", "Ship To Country", "Country of Dest"],
    "port_of_loading": ["POL", "Port of Loading", "Loading Port", "Port", "From Port"],
    "hs_code": ["HS Code", "HSN", "ITC HS", "HSN Code", "Tariff Code", "H.S. Code"],
    "product_description": ["Description", "Item", "Description of Goods", "Product", "Material", "Item Desc", "Vivran"],
    "quantity": ["Qty", "Quantity", "Net Qty", "QTY", "Matra", "Quantity Shipped"],
    "unit": ["Unit", "UOM", "Units", "Unit of Measure"],
    "fob_value_inr": ["FOB Value (INR)", "FOB Value", "Value INR", "Amount", "FOB ₹", "Amt (Rs)", "Invoice Value", "Rakam", "FOB INR"],
    "shipping_bill_no": ["Shipping Bill No", "SB No", "S/B No.", "SB Number", "Shipping Bill"],
    "exporter_gstin": ["GSTIN", "Our GSTIN", "GST No", "Exporter GST", "GSTN"],
    "iec_code": ["IEC", "IEC No", "IEC Code", "Importer Exporter Code"],
    "customer_name": ["Party Name", "Customer", "Buyer Name", "Recipient Name", "Party", "Client Name", "Customer Name"],
    "customer_gstin": ["GSTIN/UIN", "Party GSTIN", "GSTIN of Recipient", "Buyer GSTIN", "GST No", "Cust GSTIN"],
    "customer_pan": ["PAN", "PAN No", "Party PAN", "PAN Number"],
    "place_of_supply": ["Place of Supply", "POS", "State", "Supply State"],
    "taxable_value": ["Taxable Value", "Taxable Amt", "Assessable Value", "Basic Amount", "Txbl Value"],
    "gst_rate": ["Rate", "GST %", "Tax Rate", "GST Rate (%)", "Rate of Tax"],
    "cgst": ["CGST", "CGST Amt", "Central Tax"],
    "sgst": ["SGST", "SGST Amt", "State Tax", "SGST/UTGST"],
    "igst": ["IGST", "IGST Amt", "Integrated Tax"],
    "invoice_total": ["Invoice Value", "Total", "Bill Amount", "Net Amount", "Total Amount", "Kul Rakam"],
    "customer_phone": ["Mobile", "Contact No", "Phone", "Mob. No.", "Party Mobile"],
    "customer_pincode": ["PIN", "Pincode", "PIN Code", "Postal Code", "Zip"],
    "first_name": ["First Name", "First", "FName", "Given Name", "first_name"],
    "last_name": ["Last Name", "Surname", "LName", "Family Name"],
    "full_name": ["Name", "Full Name", "Contact Name", "Contact Person"],
    "email": ["Email", "E-mail", "Email Address", "Mail ID", "Work Email"],
    "phone": ["Phone", "Mobile", "Mob", "Contact Number", "Cell"],
    "company": ["Company", "Organisation", "Account Name", "Firm", "Company Name"],
    "job_title": ["Title", "Designation", "Role", "Job Title", "Position"],
    "city": ["City", "Town", "Location", "Sheher"],
    "state": ["State", "Region", "Rajya", "Province"],
    "pincode": ["Pincode", "PIN", "Zip Code", "Postal Code"],
    "created_at": ["Created On", "Date Added", "Created", "Signup Date", "Added On"],
    "annual_revenue_inr": ["Revenue", "Annual Turnover", "Turnover (INR)", "Annual Revenue", "Revenue (Rs)"],
}
# Novel phrasings that appear in NO schema synonym list. Pool A is used for the dev/calibration split,
# pool B only for the held-out test split, so the test measures generalisation, not memorised synonyms.
UNSEEN_HEADERS = {
    "invoice_no": ["Export Inv. Ref", "Document No", "Tax Inv #", "Our Ref No"],
    "invoice_date": ["Billing Date", "Doc Date", "Date of Issue", "Invoiced On"],
    "buyer_name": ["Overseas Party", "Consignee Co.", "Sold To", "Foreign Buyer"],
    "destination_country": ["Final Destination", "Country (Dest)", "Export To", "Discharge Country"],
    "port_of_loading": ["Port of Export", "Origin Port", "Load Port", "Exit Port"],
    "hs_code": ["Commodity Code", "HS Classification", "Customs Code", "Tariff Heading"],
    "product_description": ["Item Name", "Goods Description", "Material Desc.", "Particulars"],
    "quantity": ["Shipped Qty", "No. of Units", "Total Qty", "Qty Exported"],
    "unit": ["Measure", "Qty Unit", "U/M", "Unit Type"],
    "fob_value_inr": ["Value (FOB, ₹)", "Export Value Rs", "FOB Amt INR", "Shipment Value"],
    "shipping_bill_no": ["SB Ref", "Customs SB #", "Shipping Bill Ref", "SBill No"],
    "exporter_gstin": ["Exporter GST Regn", "Seller GSTIN", "GST Regn No", "Supplier GSTIN"],
    "iec_code": ["DGFT IEC", "Exporter Code", "IE Code", "IEC Number"],
    "customer_name": ["Billed To", "Receiver Name", "Customer A/c", "Debtor"],
    "customer_gstin": ["Receiver GST", "Recipient GSTIN", "Billed To GSTIN", "Customer GST Regn"],
    "customer_pan": ["Income Tax PAN", "PAN of Party", "Permanent Account No", "Party PAN No."],
    "place_of_supply": ["Supply Place", "Destination State", "State of Delivery", "Consumption State"],
    "taxable_value": ["Taxable (₹)", "Value Before GST", "Net Taxable", "Pre-tax Value"],
    "gst_rate": ["Tax %", "GST Slab", "Applicable Rate", "Rate %"],
    "cgst": ["Central GST", "CGST (₹)", "C-GST", "CGST Value"],
    "sgst": ["State GST", "SGST (₹)", "S-GST", "SGST Value"],
    "igst": ["Integrated GST", "IGST (₹)", "I-GST", "IGST Value"],
    "invoice_total": ["Net Payable", "Gross Amount", "Total Incl. GST", "Amount Payable"],
    "customer_phone": ["Customer Mobile #", "Party Contact", "WhatsApp No", "Phone (Party)"],
    "customer_pincode": ["Zip/PIN", "Postcode", "Area PIN", "PIN (Party)"],
    "first_name": ["Name (First)", "Christian Name", "Forename(s)", "First Nm"],
    "last_name": ["Name (Last)", "Family Nm", "Last Nm", "Second Name"],
    "full_name": ["Person", "Contact Full Name", "Person Name", "Name of Contact"],
    "email": ["Mail", "Email ID (Work)", "Official Email", "E-mail Addr"],
    "phone": ["Mobile No.", "Phone #", "WhatsApp", "Contact Mobile"],
    "company": ["Company/Org", "Business Name", "Employer Name", "Organization"],
    "job_title": ["Designation/Title", "Job Role", "Position Held", "Post"],
    "city": ["City/Town", "Base City", "Office City", "Located In"],
    "state": ["State/UT", "Home State", "Office State", "State Name"],
    "pincode": ["Zip/PIN", "PIN Code (Office)", "Postcode", "Area Code"],
    "created_at": ["First Seen", "Record Created", "Entry Date", "Captured On"],
    "annual_revenue_inr": ["Yearly Turnover", "Company Size (₹)", "Revenue p.a.", "Annual Sales"],
}


def unseen_pool(field: str, split: str) -> list[str]:
    pool = UNSEEN_HEADERS.get(field, [])
    return pool[0::2] if split == "A" else pool[1::2]


DISTRACTORS = {
    "export_manifest": ["Sr No", "Container No", "Vessel Name", "Remarks", "Freight (USD)", "Salesperson", "Payment Terms", "BL Date"],
    "gst_invoice": ["Sr No", "Remarks", "E-Way Bill No", "Salesman", "Round Off", "Narration", "Due Date"],
    "crm_contacts": ["Lead Source", "Owner", "Notes", "LinkedIn URL", "Last Contacted", "Status"],
}
GROUPS = {
    "export_manifest": {"Shipment": ["port_of_loading", "destination_country", "shipping_bill_no"],
                        "Goods": ["hs_code", "product_description", "quantity", "unit"]},
    "gst_invoice": {"Party Details": ["customer_name", "customer_gstin", "customer_pan"],
                    "Tax": ["gst_rate", "cgst", "sgst", "igst"]},
    "crm_contacts": {"Contact": ["first_name", "last_name", "full_name", "email", "phone"],
                     "Address": ["city", "state", "pincode"]},
}
DATE_FORMATS = ["%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d-%b-%Y", "%Y-%m-%d", "%d %b %y", "%m/%d/%Y"]
REQUIRED = {"export_manifest": {"invoice_no", "invoice_date", "buyer_name", "quantity", "fob_value_inr"},
            "gst_invoice": {"invoice_no", "invoice_date", "customer_name", "taxable_value", "invoice_total"},
            "crm_contacts": {"first_name", "email"}}


def make_pan(rng: random.Random, kind: str = "C") -> str:
    L = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return "".join(rng.choice(L) for _ in range(3)) + kind + rng.choice(L) + f"{rng.randint(0, 9999):04d}" + rng.choice(L)


def make_gstin(rng: random.Random, state: str, pan: str | None = None) -> str:
    body = f"{state}{pan or make_pan(rng)}{rng.choice('123')}Z"
    return body + gstin_check_char(body)


def make_phone(rng: random.Random) -> str:
    return rng.choice("6789") + "".join(str(rng.randint(0, 9)) for _ in range(9))


def make_pincode(rng: random.Random, state: str) -> str:
    prefix = STATES[state][1]
    return prefix + "".join(str(rng.randint(0, 9)) for _ in range(6 - len(prefix)))


# ------------------------------------------------------------------ clean records
def records(schema: str, n: int, rng: random.Random) -> list[dict]:
    start = date(2026, 4, 1)
    out = []
    if schema == "export_manifest":
        pan = make_pan(rng, "F")
        gstin = make_gstin(rng, "08", pan)
        for k in range(n):
            prod, hs, unit = rng.choice(PRODUCTS)
            qty = round(rng.uniform(5, 400), 2) if unit != "PCS" else float(rng.randint(10, 500))
            rate = {"MT": rng.uniform(18000, 60000), "SQM": rng.uniform(900, 4500), "SQFT": rng.uniform(80, 400),
                    "PCS": rng.uniform(300, 6000)}[unit]
            out.append({
                "invoice_no": f"SSE/EXP/26-27/{k + 1:03d}", "invoice_date": start + timedelta(days=rng.randint(0, 240)),
                "buyer_name": rng.choice(BUYERS), "destination_country": rng.choice(COUNTRIES),
                "port_of_loading": rng.choice(PORTS), "hs_code": hs, "product_description": prod,
                "quantity": qty, "unit": unit, "fob_value_inr": round(qty * rate, 2),
                "shipping_bill_no": str(rng.randint(1000000, 9999999)), "exporter_gstin": gstin, "iec_code": pan,
            })
    elif schema == "gst_invoice":
        for k in range(n):
            st = rng.choice(list(STATES))
            pan = make_pan(rng, rng.choice("CFP"))
            taxable = round(rng.uniform(5000, 900000), 2)
            rate = rng.choice([5.0, 12.0, 18.0, 28.0])
            intra = st == "08"
            tax = round(taxable * rate / 100, 2)
            out.append({
                "invoice_no": f"RMT/{k + 1:04d}/26-27", "invoice_date": start + timedelta(days=rng.randint(0, 240)),
                "customer_name": rng.choice(IN_COMPANIES), "customer_gstin": make_gstin(rng, st, pan), "customer_pan": pan,
                "place_of_supply": f"{st}-{STATES[st][0]}", "taxable_value": taxable, "gst_rate": rate,
                "cgst": round(tax / 2, 2) if intra else 0.0, "sgst": round(tax / 2, 2) if intra else 0.0,
                "igst": 0.0 if intra else tax, "invoice_total": round(taxable + tax, 2),
                "customer_phone": make_phone(rng), "customer_pincode": make_pincode(rng, st),
            })
    else:
        for _ in range(n):
            st = rng.choice(list(STATES))
            fn, ln = rng.choice(FIRST), rng.choice(LAST)
            comp = rng.choice(IN_COMPANIES)
            dom = "".join(ch for ch in comp.lower() if ch.isalnum())[:14] + ".in"
            out.append({
                "first_name": fn, "last_name": ln, "email": f"{fn.lower()}.{ln.lower()}@{dom}",
                "phone": make_phone(rng), "company": comp, "job_title": rng.choice(TITLES),
                "city": rng.choice(CITIES[st]), "state": STATES[st][0], "pincode": make_pincode(rng, st),
                "created_at": start + timedelta(days=rng.randint(0, 240)),
                "annual_revenue_inr": float(rng.choice([25, 40, 75, 120, 300, 850, 1500, 4200])) * 1e5,
            })
    return out


# ------------------------------------------------------------------ customer style
@dataclass
class Style:
    customer: str
    schema: str
    fmt: str  # xlsx | csv
    headers: dict[str, str]
    order: list[str]  # final column order (field names or distractor:<name>)
    date_fmt: str
    amount_fmt: str  # plain | indian | rupee | lakh_mixed | slash
    phone_fmt: str
    qty_mode: str  # separate | combined | header_unit
    name_mode: str  # split | full
    native_dates: bool
    title_rows: int
    group_header: bool
    totals_row: bool
    footer: bool
    blank_gap: bool
    side_table: bool
    delimiter: str = ","
    encoding: str = "utf-8"
    error_rate: float = 0.03
    dropped: list[str] = field(default_factory=list)


def make_style(customer: str, schema: str, rng: random.Random, unseen: str | None = None,
               unseen_rate: float = 0.5) -> Style:
    from ..schema import load_schema

    fields = load_schema(schema).names
    qty_mode = rng.choice(["separate", "separate", "combined", "header_unit"]) if schema == "export_manifest" else "separate"
    name_mode = rng.choice(["split", "split", "full"]) if schema == "crm_contacts" else "split"
    optional = [f for f in fields if f not in REQUIRED[schema] and f != "unit"]
    dropped = rng.sample(optional, rng.randint(0, min(3, len(optional))))
    if qty_mode in ("combined", "header_unit"):
        dropped.append("unit")
    present = [f for f in fields if f not in dropped]
    if name_mode == "full":
        present = ["full_name" if f == "first_name" else f for f in present if f != "last_name"]
    headers = {}
    for f in present:
        pool = unseen_pool(f, unseen) if unseen else []
        headers[f] = rng.choice(pool) if pool and rng.random() < unseen_rate else rng.choice(HEADER_VARIANTS[f])
    if qty_mode == "header_unit":
        headers["quantity"] = rng.choice(["Qty (MT)", "Quantity (MT)", "Net Qty (MT)"])
    if rng.random() < 0.35:  # some exporters SHOUT or snake_case everything
        style = rng.choice(["upper", "snake"])
        headers = {k: (v.upper() if style == "upper" else v.lower().replace(" ", "_").replace(".", "")) for k, v in headers.items()}
    distractors = rng.sample(DISTRACTORS[schema], rng.randint(1, 3))
    order = present + [f"distractor:{d}" for d in distractors]
    rng.shuffle(order)
    if "distractor:Sr No" in order:  # serial numbers come first in real registers
        order.remove("distractor:Sr No")
        order.insert(0, "distractor:Sr No")
    fmt = rng.choice(["xlsx", "xlsx", "csv"])
    return Style(
        customer=customer, schema=schema, fmt=fmt, headers=headers, order=order,
        date_fmt=rng.choices(DATE_FORMATS, weights=[5, 3, 2, 3, 2, 2, 1])[0],
        amount_fmt=rng.choice(["plain", "indian", "rupee", "lakh_mixed", "slash"]),
        phone_fmt=rng.choice(["plain", "spaced", "plus91", "zero"]),
        qty_mode=qty_mode, name_mode=name_mode, native_dates=fmt == "xlsx" and rng.random() < 0.4,
        title_rows=rng.choice([0, 0, 1, 2, 3]), group_header=rng.random() < 0.3, totals_row=rng.random() < 0.5,
        footer=rng.random() < 0.35, blank_gap=rng.random() < 0.2, side_table=rng.random() < 0.2,
        delimiter=rng.choice([",", ",", ";"]) if fmt == "csv" else ",",
        encoding=rng.choice(["utf-8", "utf-8", "cp1252"]) if fmt == "csv" else "utf-8",
        dropped=dropped,
    )


# ------------------------------------------------------------------ formatting
def fmt_amount(x: float, style: str, rng: random.Random) -> str:
    if style == "plain":
        return f"{x:.2f}"
    if style == "indian":
        return format_inr(x)
    if style == "rupee":
        return "₹" + format_inr(x)
    if style == "slash":
        return format_inr(x).split(".")[0] + "/-"
    if x >= 1e5 and rng.random() < 0.3:  # lakh_mixed
        return f"{x / 1e5:.2f} Lakh" if x < 1e7 else f"{x / 1e7:.2f} Cr"
    return format_inr(x)


def fmt_phone(p: str, style: str) -> str:
    return {"plain": p, "spaced": f"{p[:5]} {p[5:]}", "plus91": f"+91-{p}", "zero": f"0{p}"}[style]


def cell_value(fname: str, rec: dict, st: Style, rng: random.Random):
    if fname == "full_name":
        return f"{rec['first_name']} {rec['last_name']}"
    v = rec[fname]
    if isinstance(v, date):
        if st.native_dates:
            return v
        return v.strftime(st.date_fmt)
    if fname == "quantity":
        q = f"{v:g}"
        return f"{q} {rec['unit']}" if st.qty_mode == "combined" else q
    if fname in ("fob_value_inr", "taxable_value", "cgst", "sgst", "igst", "invoice_total", "annual_revenue_inr"):
        return fmt_amount(v, st.amount_fmt, rng)
    if fname in ("phone", "customer_phone"):
        return fmt_phone(v, st.phone_fmt)
    if fname == "gst_rate":
        return f"{v:g}%" if rng.random() < 0.5 else f"{v:g}"
    if fname == "unit" and rng.random() < 0.3:
        return {"MT": "Tons", "SQM": "sq.m", "SQFT": "sft", "PCS": "Nos"}.get(v, v)
    return v


def distractor_value(name: str, k: int, rng: random.Random):
    return {
        "Sr No": k + 1, "Container No": f"MSKU{rng.randint(1000000, 9999999)}", "Vessel Name": rng.choice(["MSC Aurora", "Maersk Kolkata", "CMA CGM Tage"]),
        "Remarks": rng.choice(["", "urgent", "part shipment", "LC at sight", ""]), "Freight (USD)": f"{rng.uniform(800, 4000):.2f}",
        "Salesperson": rng.choice(["Ramesh", "Suresh", "Anil"]), "Payment Terms": rng.choice(["30% advance", "LC", "DA 60 days"]),
        "BL Date": (date(2026, 4, 1) + timedelta(days=rng.randint(0, 240))).strftime("%d/%m/%Y"),
        "E-Way Bill No": str(rng.randint(10**11, 10**12 - 1)), "Salesman": rng.choice(["Mahesh", "Dinesh"]),
        "Round Off": f"{rng.uniform(-0.99, 0.99):.2f}", "Narration": rng.choice(["Being goods sold", "Sale of marble", ""]),
        "Due Date": (date(2026, 5, 1) + timedelta(days=rng.randint(0, 240))).strftime("%d-%m-%Y"),
        "Lead Source": rng.choice(["Website", "Referral", "IndiaMART", "Trade Fair"]), "Owner": rng.choice(["Dakshraj", "Piyush", "Tejas"]),
        "Notes": rng.choice(["call back", "", "sent catalogue"]), "LinkedIn URL": f"https://linkedin.com/in/user{rng.randint(100, 999)}",
        "Last Contacted": (date(2026, 6, 1) + timedelta(days=rng.randint(0, 150))).strftime("%d/%m/%Y"), "Status": rng.choice(["Hot", "Warm", "Cold"]),
    }[name]


def corrupt(fname: str, value, st: Style, rng: random.Random, blanked: set | None = None, k: int = 0):
    if value in (None, "") or rng.random() > st.error_rate:
        return value
    if fname in ("exporter_gstin", "customer_gstin") and isinstance(value, str):
        last = value[-1]
        return value[:-1] + ("A" if last != "A" else "B")  # checksum now fails
    if fname not in REQUIRED[st.schema] and rng.random() < 0.6:
        if blanked is not None:
            blanked.add((k, fname))
        return None
    return value


# ------------------------------------------------------------------ writer
def truth_targets(key: str, st: Style) -> list[str]:
    if key.startswith("distractor:"):
        return []
    if key == "full_name":
        return ["first_name", "last_name"]
    if key == "quantity" and st.qty_mode == "combined":
        return ["quantity", "unit"]
    return [key]


def header_label(key: str, st: Style) -> str:
    return key.split(":", 1)[1] if key.startswith("distractor:") else st.headers[key]


def render(st: Style, recs: list[dict], rng: random.Random) -> tuple[list[list], dict]:
    """Build the sheet grid + structural truth."""
    grid: list[list] = []
    blanked: set = set()
    width = len(st.order)
    titles = ["SHREE STONE EXPORTS", "Export Register FY 2026-27", "Generated from Tally on 05/12/2026"]
    if st.schema == "gst_invoice":
        titles = ["RAJASTHAN MARBLE TRADERS", "Sales Register (B2B) Apr-Nov 2026", "GSTIN: 08AAAPM1234C1Z5"]
    if st.schema == "crm_contacts":
        titles = ["Contacts export", "Owner: All", "Exported 05-Dec-2026"]
    for t in titles[: st.title_rows]:
        grid.append([t] + [None] * (width - 1))
    if st.title_rows:
        grid.append([None] * width)
    group_row = None
    if st.group_header:
        group_row = [None] * width
        for gname, members in GROUPS[st.schema].items():
            idx = [i for i, k in enumerate(st.order) if k in members]
            # only label contiguous runs of >= 2 columns
            runs, run = [], []
            for i in idx:
                if run and i != run[-1] + 1:
                    runs.append(run)
                    run = []
                run.append(i)
            if run:
                runs.append(run)
            for run in runs:
                if len(run) >= 2:
                    for i in run:
                        group_row[i] = gname
        if sum(g is not None for g in group_row) < 2:
            group_row = None
        else:
            grid.append(group_row)
    header_row_idx = len(grid)
    grid.append([header_label(k, st) for k in st.order])
    gap_at = rng.randint(3, max(4, len(recs) - 3)) if st.blank_gap and len(recs) > 8 else None
    for k, rec in enumerate(recs):
        if gap_at is not None and k == gap_at:
            grid.append([None] * width)
        row = []
        for key in st.order:
            if key.startswith("distractor:"):
                row.append(distractor_value(key.split(":", 1)[1], k, rng))
            else:
                row.append(corrupt(key, cell_value(key, rec, st, rng), st, rng, blanked, k))
        grid.append(row)
    if st.totals_row:
        tot = [None] * width
        tot[0] = rng.choice(["Total", "Grand Total", "TOTAL"])
        for i, key in enumerate(st.order):
            if key in ("fob_value_inr", "taxable_value", "invoice_total"):
                tot[i] = format_inr(sum(r[key] for r in recs))
        if tot[0] is not None and st.order[0].startswith("distractor:Sr"):
            pass
        grid.append(tot)
    if st.footer:
        grid.append([None] * width)
        grid.append(["Prepared by: Accounts Dept"] + [None] * (width - 1))
        grid.append(["This is a computer generated statement"] + [None] * (width - 1))
    side = None
    if st.side_table:
        side = [["Summary", None], ["Country/Party", "Count"]]
        counts: dict = {}
        key = "destination_country" if st.schema == "export_manifest" else ("customer_name" if st.schema == "gst_invoice" else "state")
        for r in recs:
            counts[r[key]] = counts.get(r[key], 0) + 1
        for name, c in list(counts.items())[:5]:
            side.append([name, c])
        for gr in grid:
            gr.extend([None, None])
        for i, srow in enumerate(side):
            r = header_row_idx + i
            if r < len(grid):
                grid[r].extend(srow)
        w = max(len(r) for r in grid)
        for gr in grid:
            gr.extend([None] * (w - len(gr)))
    columns = [{"header": header_label(k, st), "targets": truth_targets(k, st),
                "group": (group_row[i] if group_row else None)} for i, k in enumerate(st.order)]
    struct = {"header_row": header_row_idx, "group_header": group_row is not None, "n_rows": len(recs),
              "columns": columns, "unit_constant": "MT" if st.qty_mode == "header_unit" else None,
              "blanked": sorted([k, f] for k, f in blanked)}
    return grid, struct


def write_file(grid: list[list], path: Path, st: Style) -> Path:
    if st.fmt == "xlsx":
        import openpyxl

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        for row in grid:
            ws.append(row)
        # merge group-header cells like a real export
        for r_idx, row in enumerate(grid, start=1):
            if r_idx > 6:
                break
            c = 0
            while c < len(row):
                v = row[c]
                if isinstance(v, str) and v in {g for gs in GROUPS.values() for g in gs}:
                    end = c
                    while end + 1 < len(row) and row[end + 1] == v:
                        end += 1
                    if end > c:
                        for k in range(c + 2, end + 2):
                            ws.cell(r_idx, k).value = None
                        ws.merge_cells(start_row=r_idx, start_column=c + 1, end_row=r_idx, end_column=end + 1)
                    c = end + 1
                else:
                    c += 1
        path = path.with_suffix(".xlsx")
        wb.save(path)
        return path
    path = path.with_suffix(".csv")
    with open(path, "w", newline="", encoding=st.encoding, errors="replace") as fh:
        w = csv.writer(fh, delimiter=st.delimiter)
        for row in grid:
            # CSV exports leave merged group labels only in the first cell
            w.writerow(["" if v is None else (v.isoformat() if isinstance(v, date) else v) for v in row])
    return path


def _dedupe_csv_groups(grid: list[list]) -> list[list]:
    out = []
    groups = {g for gs in GROUPS.values() for g in gs}
    for row in grid:
        if any(isinstance(v, str) and v in groups for v in row):
            new, prev = [], None
            for v in row:
                new.append(None if (v == prev and v in groups) else v)
                prev = v
            out.append(new)
        else:
            out.append(row)
    return out


def clean_truth(st: Style, recs: list[dict], blanked: list | None = None) -> dict:
    """Typed clean values per target field (for cleaning accuracy). Blanked cells are unrecoverable -> None."""
    gone = {(k, f) for k, f in (blanked or [])}
    if any(f == "full_name" for _, f in gone):
        gone |= {(k, x) for k, f in list(gone) if f == "full_name" for x in ("first_name", "last_name")}
    if st.qty_mode == "combined":
        gone |= {(k, "unit") for k, f in list(gone) if f == "quantity"}
    out: dict[str, list] = {}
    fields = {t for k in st.order for t in truth_targets(k, st)}
    for f in fields:
        vals = []
        for k, r in enumerate(recs):
            v = None if (k, f) in gone else r[f]
            vals.append(v.isoformat() if isinstance(v, date) else v)
        out[f] = vals
    if st.qty_mode == "header_unit":
        out["unit"] = ["MT"] * len(recs)  # header says MT; generator's per-row unit is not shown
    return out


def generate(out_dir: str | Path, n_customers: int, files_per_customer: int = 2, seed: int = 0,
             schemas: tuple[str, ...] = ("export_manifest", "gst_invoice", "crm_contacts"),
             unseen: str | None = None, unseen_rate: float = 0.5) -> list[Path]:
    """unseen='A' (dev) or 'B' (test) mixes in header phrasings that no schema synonym covers."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    written = []
    for c in range(n_customers):
        schema = schemas[c % len(schemas)]
        cust = f"cust{seed}_{c:02d}"
        st = make_style(cust, schema, random.Random(rng.random()), unseen, unseen_rate)
        for k in range(files_per_customer):
            frng = random.Random(rng.random())
            recs = records(schema, frng.randint(30, 160), frng)
            if st.qty_mode == "header_unit":
                for r in recs:  # a single-unit register (e.g. blocks in MT)
                    r["unit"] = "MT"
            grid, struct = render(st, recs, frng)
            if st.fmt == "csv":
                grid = _dedupe_csv_groups(grid)
            path = write_file(grid, out_dir / f"{cust}_f{k + 1}", st)
            truth = {"file": path.name, "customer": cust, "schema": schema, "file_index": k, "format": st.fmt,
                     "quirks": {k2: getattr(st, k2) for k2 in ("title_rows", "group_header", "totals_row", "footer",
                                                                "blank_gap", "side_table", "qty_mode", "name_mode",
                                                                "date_fmt", "amount_fmt", "native_dates")},
                     **struct, "clean": clean_truth(st, recs, struct["blanked"])}
            path.with_suffix(".truth.json").write_text(json.dumps(truth, default=str))
            written.append(path)
    return written
