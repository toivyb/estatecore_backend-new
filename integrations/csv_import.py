"""CSV import that works with ANY platform's exports (AppFolio, Rent Manager, Buildium, spreadsheets).

Headers are matched by synonym after lower-casing and stripping punctuation, so "Lease From", "lease_from"
and "Start Date" all land on `start_date`. A caller can also pass an explicit {our_field: "Their Column"} map.
"""
import csv
import io
import re

FIELDS = {
    "properties": {
        "ext_id": ["propertyid", "propertyid", "id", "propertycode", "propertynumber", "propid"],
        "name": ["propertyname", "property", "name", "buildingname", "building"],
        "address": ["address", "propertyaddress", "streetaddress", "street", "location"],
        "units": ["units", "unitcount", "numberofunits", "totalunits", "ofunits"],
    },
    "tenants": {
        "ext_id": ["tenantid", "residentid", "tenantnumber", "occupantid", "id", "tenantcode"],
        "name": ["tenant", "tenantname", "resident", "residentname", "name", "fullname", "primarytenant"],
        "email": ["email", "emailaddress", "tenantemail", "primaryemail"],
        "plate": ["plate", "licenseplate", "vehicleplate"],
    },
    "leases": {
        "ext_id": ["leaseid", "leasenumber", "id"],
        "tenant_ext_id": ["tenantid", "residentid", "tenantnumber", "occupantid"],
        "property_ext_id": ["propertyid", "propertycode", "propid"],
        "unit": ["unit", "unitnumber", "unitname", "unitno", "apt"],
        "monthly_rent": ["rent", "monthlyrent", "currentrent", "marketrent", "leaserent", "rentamount"],
        "deposit": ["deposit", "securitydeposit", "depositamount"],
        "start_date": ["leasefrom", "startdate", "leasestart", "movein", "moveindate", "begindate", "from"],
        "end_date": ["leaseto", "enddate", "leaseend", "expirationdate", "leaseexpires", "to", "expires"],
        "active": ["active", "status", "isactive", "leasestatus"],
    },
    "invoices": {
        "ext_id": ["chargeid", "invoiceid", "transactionid", "id", "invoicenumber"],
        "tenant_ext_id": ["tenantid", "residentid", "occupantid"],
        "property_ext_id": ["propertyid", "propertycode"],
        "amount": ["amount", "chargeamount", "amountdue", "total", "charge"],
        "due_date": ["duedate", "date", "chargedate", "postdate", "due"],
        "paid": ["paid", "ispaid", "status", "settled"],
    },
    "payments": {
        "ext_id": ["paymentid", "receiptid", "transactionid", "id", "receiptnumber"],
        "tenant_ext_id": ["tenantid", "residentid", "occupantid"],
        "invoice_ext_id": ["chargeid", "invoiceid"],
        "amount": ["amount", "paymentamount", "amountpaid", "receipt", "total"],
        "date": ["date", "paymentdate", "receiptdate", "paiddate", "postdate"],
        "method": ["method", "paymentmethod", "paymenttype", "type"],
    },
    "maintenance": {
        "ext_id": ["workorderid", "workordernumber", "ticketid", "issueid", "id", "servicerequestid"],
        "tenant_ext_id": ["tenantid", "residentid", "occupantid"],
        "property_ext_id": ["propertyid", "propertycode"],
        "title": ["title", "summary", "jobdescription", "problem", "issue", "subject", "category"],
        "description": ["description", "details", "notes", "workorderdescription"],
        "status": ["status", "state", "workorderstatus"],
    },
}

# Reports an AppFolio / Rent Manager user can export today, and what they become. Rent roll style
# exports (property, unit, tenant, rent, dates, no ids) are handled by `rent_roll` below.
RENT_ROLL_HINT = {"property", "unit", "tenant", "rent"}


def _norm(h):
    return re.sub(r"[^a-z0-9]", "", str(h or "").lower())


def read_csv(data):
    text = data.decode("utf-8-sig", errors="replace") if isinstance(data, bytes) else data
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return [], []
    return rows[0], rows[1:]


def map_columns(entity, header, explicit=None):
    """{our_field: column index}. Explicit map wins; otherwise first matching synonym, in synonym priority."""
    norm = [_norm(h) for h in header]
    out = {}
    for field, syns in FIELDS[entity].items():
        if explicit and field in explicit:
            want = _norm(explicit[field])
            if want in norm:
                out[field] = norm.index(want)
            continue
        for s in syns:
            if s in norm and norm.index(s) not in out.values():
                out[field] = norm.index(s)
                break
    return out


def parse(entity, data, explicit_map=None):
    """-> (records, mapping_report). Rows come back as normalized dicts ready for core.apply_records."""
    if entity not in FIELDS:
        raise ValueError(f"entity must be one of {sorted(FIELDS)}")
    header, rows = read_csv(data)
    cols = map_columns(entity, header, explicit_map)
    records = []
    for i, row in enumerate(rows, start=2):
        rec = {f: (row[idx].strip() if idx < len(row) else "") for f, idx in cols.items()}
        records.append(rec)
    report = {"matched": {f: header[i] for f, i in cols.items()},
              "unmatched_fields": [f for f in FIELDS[entity] if f not in cols],
              "rows": len(rows)}
    return records, report


def derive_ids(entity, records):
    """Many exports have no id column: derive stable ids from natural keys so re-imports update, not duplicate."""
    for r in records:
        if entity == "properties" and not r.get("ext_id"):
            r["ext_id"] = _norm(r.get("name"))
        elif entity == "tenants" and not r.get("ext_id"):
            r["ext_id"] = _norm(r.get("email")) or _norm(r.get("name"))
    return records


ROLL = {
    "property": ["property", "propertyname", "building", "buildingname"],
    "address": ["address", "propertyaddress", "streetaddress"],
    "unit": ["unit", "unitnumber", "unitname", "unitno", "apt"],
    "tenant": ["tenant", "tenantname", "resident", "residentname", "name", "primarytenant"],
    "email": ["email", "emailaddress", "tenantemail"],
    "rent": ["rent", "monthlyrent", "currentrent", "leaserent", "rentamount"],
    "deposit": ["deposit", "securitydeposit"],
    "start": ["leasefrom", "startdate", "leasestart", "movein", "moveindate", "from"],
    "end": ["leaseto", "enddate", "leaseend", "expirationdate", "leaseexpires", "to"],
}


def parse_rent_roll(data):
    """One 'rent roll' export (property, unit, tenant, rent, lease dates) -> properties + tenants + leases.

    Ids are derived from names so re-importing next week's rent roll updates rows instead of duplicating.
    Vacant rows (no tenant) still create the property.
    """
    header, rows = read_csv(data)
    norm = [_norm(h) for h in header]
    idx = {}
    for field, syns in ROLL.items():
        for s in syns:
            if s in norm:
                idx[field] = norm.index(s)
                break
    if "property" not in idx:
        raise ValueError("Could not find a Property column in this file")
    props, tenants, leases = {}, {}, []
    for row in rows:
        g = lambda f: (row[idx[f]].strip() if f in idx and idx[f] < len(row) else "")
        pname = g("property")
        if not pname:
            continue
        pid = _norm(pname)
        p = props.setdefault(pid, {"ext_id": pid, "name": pname, "address": g("address"), "units": 0})
        if g("unit"):
            p["units"] += 1
        tname = g("tenant")
        if not tname or tname.lower() in ("vacant", "vacancy", "-"):
            continue
        tid = _norm(g("email")) or _norm(tname)
        tenants.setdefault(tid, {"ext_id": tid, "name": tname, "email": g("email")})
        leases.append({"ext_id": f"{pid}:{_norm(g('unit'))}:{tid}", "tenant_ext_id": tid, "property_ext_id": pid,
                       "unit": g("unit"), "monthly_rent": g("rent"), "deposit": g("deposit"),
                       "start_date": g("start"), "end_date": g("end")})
    for p in props.values():
        p["units"] = p["units"] or 1
    report = {"matched": {f: header[i] for f, i in idx.items()}, "rows": len(rows)}
    return {"properties": list(props.values()), "tenants": list(tenants.values()), "leases": leases}, report
