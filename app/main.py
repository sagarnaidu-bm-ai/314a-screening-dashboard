"""314a Screening Tool — FastAPI backend."""

import io
import csv
import uuid
from datetime import datetime, timezone

import pandas as pd
from fastapi import FastAPI, UploadFile, File, Depends, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.database import get_db, init_db
from app.models import Subject, UploadBatch, ScreeningResult, ReviewedPair
from app.data_loader import load_user_base, get_cache_info
from app.screening import screen_subjects

app = FastAPI(title="314a Screening Tool")


@app.on_event("startup")
def startup():
    init_db()


# ── Upload 314a CSV ──────────────────────────────────────────────────────────

@app.post("/api/upload")
async def upload_csv(file: UploadFile = File(...), db: Session = Depends(get_db)):
    if not file.filename.endswith(".csv"):
        raise HTTPException(400, "Only CSV files accepted")

    content = await file.read()
    text = content.decode("utf-8-sig")  # handle BOM
    reader = csv.DictReader(io.StringIO(text))

    batch = UploadBatch(filename=file.filename)
    db.add(batch)
    db.flush()

    count = 0
    skipped = 0
    seen = set()
    for row in reader:
        # Normalize column names: strip whitespace, lowercase
        row = {k.strip().lower(): v.strip() if v else None for k, v in row.items()}

        # Deduplicate exact duplicate rows only (all fields identical)
        # Keep entries where any field differs (e.g., different address for same person)
        dedup_key = tuple(
            (v or "").lower() for v in row.values()
        )
        if dedup_key in seen:
            skipped += 1
            continue
        seen.add(dedup_key)

        subj = Subject(
            batch_id=batch.id,
            tracking_number=row.get("tracking_number"),
            last_name=row.get("last_name"),
            first_name=row.get("first_name"),
            middle_name=row.get("middle_name"),
            suffix=row.get("suffix"),
            alias_last_name=row.get("alias_last_name"),
            alias_first_name=row.get("alias_first_name"),
            alias_middle_name=row.get("alias_middle_name"),
            alias_suffix=row.get("alias_suffix"),
            number=row.get("number"),
            number_type=row.get("number_type"),
            dob=row.get("dob"),
            street=row.get("street"),
            city=row.get("city"),
            state=row.get("state"),
            zip=row.get("zip"),
            country=row.get("country"),
            phone=row.get("phone"),
            electronic_address=row.get("electronic_address"),
            electronic_address_type=row.get("electronic_address_type"),
        )
        db.add(subj)
        count += 1

    batch.record_count = count
    db.commit()

    return {
        "batch_id": batch.id,
        "filename": file.filename,
        "records_added": count,
        "duplicates_skipped": skipped,
        "total_subjects_in_master": db.query(func.count(Subject.id)).scalar(),
    }


# ── List uploads ─────────────────────────────────────────────────────────────

@app.get("/api/uploads")
def list_uploads(db: Session = Depends(get_db)):
    batches = db.query(UploadBatch).order_by(UploadBatch.uploaded_at.desc()).all()
    return [
        {
            "id": b.id,
            "filename": b.filename,
            "uploaded_at": b.uploaded_at.isoformat() if b.uploaded_at else None,
            "record_count": b.record_count,
        }
        for b in batches
    ]


# ── Master subject stats ────────────────────────────────────────────────────

@app.get("/api/subjects/stats")
def subject_stats(db: Session = Depends(get_db)):
    total = db.query(func.count(Subject.id)).scalar()
    unique_tracking = db.query(func.count(func.distinct(Subject.tracking_number))).scalar()
    batches = db.query(func.count(UploadBatch.id)).scalar()
    return {
        "total_subjects": total,
        "unique_tracking_numbers": unique_tracking,
        "total_batches": batches,
    }


# ── User base info ───────────────────────────────────────────────────────────

@app.get("/api/userbase/info")
def userbase_info():
    return get_cache_info()


@app.post("/api/userbase/refresh")
def userbase_refresh():
    try:
        df = load_user_base(force_refresh=True)
        return {
            "status": "ok",
            "total_users": len(df),
            "users_with_ssn": int(df["ssn"].notna().sum()),
        }
    except Exception as e:
        raise HTTPException(500, f"Failed to refresh user base: {e}")


# ── Run screening ────────────────────────────────────────────────────────────

@app.post("/api/screen")
def run_screening(db: Session = Depends(get_db)):
    # Load all subjects from master list with batch info
    subjects = db.query(Subject, UploadBatch.filename).join(
        UploadBatch, Subject.batch_id == UploadBatch.id
    ).all()
    if not subjects:
        raise HTTPException(400, "No 314a subjects uploaded yet")

    subjects_data = []
    for s, batch_filename in subjects:
        subjects_data.append({
            "id": s.id,
            "batch_id": s.batch_id,
            "batch_filename": batch_filename,
            "tracking_number": s.tracking_number,
            "last_name": s.last_name,
            "first_name": s.first_name,
            "middle_name": s.middle_name,
            "alias_last_name": s.alias_last_name,
            "alias_first_name": s.alias_first_name,
            "number": s.number,
            "number_type": s.number_type,
            "dob": s.dob,
            "street": s.street,
            "city": s.city,
            "state": s.state,
            "zip": s.zip,
            "phone": s.phone,
            "electronic_address": s.electronic_address,
        })
    subjects_df = pd.DataFrame(subjects_data)

    # Load user base
    try:
        users_df = load_user_base(force_refresh=False)
    except Exception as e:
        raise HTTPException(500, f"Failed to load user base: {e}")

    # Load all previously reviewed pairs (both TP and FP) to exclude from results
    # Once compliance has reviewed a match, it should not reappear in subsequent screenings
    reviewed_pairs = db.query(ReviewedPair).all()
    reviewed_set = {(rp.subject_id, rp.bright_uid) for rp in reviewed_pairs}

    # Run screening
    matches = screen_subjects(subjects_df, users_df)

    # Filter out already-reviewed pairs
    if reviewed_set:
        matches = [m for m in matches if (m["subject_id"], m["bright_uid"]) not in reviewed_set]

    # Save results
    run_id = str(uuid.uuid4())[:8]
    now = datetime.now(timezone.utc)

    # Clear previous results
    db.query(ScreeningResult).delete()

    for m in matches:
        result = ScreeningResult(
            screening_run_id=run_id,
            run_at=now,
            subject_id=m["subject_id"],
            tracking_number=m.get("tracking_number"),
            subject_first_name=m.get("subject_first_name"),
            subject_last_name=m.get("subject_last_name"),
            subject_dob=m.get("subject_dob"),
            subject_number=m.get("subject_number"),
            subject_number_type=m.get("subject_number_type"),
            batch_id=m.get("batch_id"),
            batch_filename=m.get("batch_filename"),
            bright_uid=m["bright_uid"],
            user_first_name=m.get("user_first_name"),
            user_last_name=m.get("user_last_name"),
            user_dob=m.get("user_dob"),
            user_ssn_last4=m.get("user_ssn_last4"),
            user_email=m.get("user_email"),
            user_phone=m.get("user_phone"),
            match_tier=m["match_tier"],
            match_type=m["match_type"],
            match_details=m.get("match_details", ""),
        )
        db.add(result)
    db.commit()

    # Summary
    tier1 = [m for m in matches if m["match_tier"] == "Tier 1"]
    tier2 = [m for m in matches if m["match_tier"] == "Tier 2"]

    return {
        "run_id": run_id,
        "total_subjects_screened": len(subjects_df),
        "total_users_in_base": len(users_df),
        "total_matches": len(matches),
        "tier1_matches": len(tier1),
        "tier2_matches": len(tier2),
        "matches": matches,
    }


# ── Get results ──────────────────────────────────────────────────────────────

@app.get("/api/results")
def get_results(db: Session = Depends(get_db)):
    results = db.query(ScreeningResult).order_by(
        ScreeningResult.match_tier, ScreeningResult.match_type
    ).all()
    return [
        {
            "id": r.id,
            "run_id": r.screening_run_id,
            "run_at": r.run_at.isoformat() if r.run_at else None,
            "tracking_number": r.tracking_number,
            "subject_first_name": r.subject_first_name,
            "subject_last_name": r.subject_last_name,
            "subject_dob": r.subject_dob,
            "subject_number": r.subject_number,
            "subject_number_type": r.subject_number_type,
            "batch_filename": r.batch_filename,
            "bright_uid": r.bright_uid,
            "user_first_name": r.user_first_name,
            "user_last_name": r.user_last_name,
            "user_dob": r.user_dob,
            "user_ssn_last4": r.user_ssn_last4,
            "user_email": r.user_email,
            "user_phone": r.user_phone,
            "match_tier": r.match_tier,
            "match_type": r.match_type,
            "match_details": r.match_details,
            "review_status": r.review_status,
            "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
        }
        for r in results
    ]


# ── Batch-level screening summary ─────────────────────────────────────────

@app.get("/api/results/batch-summary")
def batch_summary(db: Session = Depends(get_db)):
    batches = db.query(UploadBatch).order_by(UploadBatch.uploaded_at.desc()).all()
    if not batches:
        return []

    summary = []
    for b in batches:
        total_subjects = db.query(func.count(Subject.id)).filter(
            Subject.batch_id == b.id
        ).scalar()

        # Subjects that had at least one match
        matched_subject_ids = db.query(func.distinct(ScreeningResult.subject_id)).filter(
            ScreeningResult.batch_id == b.id
        ).all()
        matched_ids = {r[0] for r in matched_subject_ids}

        tier1_count = db.query(func.count(func.distinct(ScreeningResult.subject_id))).filter(
            ScreeningResult.batch_id == b.id,
            ScreeningResult.match_tier == "Tier 1",
        ).scalar()

        tier2_only = len(matched_ids) - tier1_count  # subjects with only Tier 2 matches

        summary.append({
            "batch_id": b.id,
            "filename": b.filename,
            "uploaded_at": b.uploaded_at.isoformat() if b.uploaded_at else None,
            "total_subjects": total_subjects,
            "matched_subjects": len(matched_ids),
            "no_match_subjects": total_subjects - len(matched_ids),
            "tier1_subjects": tier1_count,
            "tier2_only_subjects": tier2_only,
        })

    return summary


# ── Export CSV ───────────────────────────────────────────────────────────────

@app.get("/api/results/export")
def export_results(db: Session = Depends(get_db)):
    results = db.query(ScreeningResult).order_by(
        ScreeningResult.match_tier, ScreeningResult.match_type
    ).all()

    if not results:
        raise HTTPException(404, "No screening results to export")

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Severity", "Match Tier", "Match Type", "Match Details",
        "Tracking Number", "Source CSV",
        "Subject First Name", "Subject Last Name", "Subject DOB",
        "Subject Number", "Subject Number Type",
        "Bright UID",
        "User First Name", "User Last Name", "User DOB",
        "User SSN Last 4", "User Email", "User Phone",
        "Screening Run ID", "Run At",
    ])
    for r in results:
        severity = "HIGH" if r.match_tier == "Tier 1" else "MEDIUM"
        writer.writerow([
            severity, r.match_tier, r.match_type, r.match_details,
            r.tracking_number, r.batch_filename or "",
            r.subject_first_name, r.subject_last_name, r.subject_dob,
            r.subject_number, r.subject_number_type,
            r.bright_uid,
            r.user_first_name, r.user_last_name, r.user_dob,
            r.user_ssn_last4, r.user_email, r.user_phone,
            r.screening_run_id, r.run_at.isoformat() if r.run_at else "",
        ])

    output.seek(0)
    now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=314a_results_{now_str}.csv"},
    )


# ── Mark review status ────────────────────────────────────────────────────────

@app.post("/api/results/{result_id}/review/{status}")
def review_result_action(result_id: int, status: str, db: Session = Depends(get_db)):
    if status not in ("true_positive", "false_positive"):
        raise HTTPException(400, "Status must be 'true_positive' or 'false_positive'")

    result = db.query(ScreeningResult).filter(ScreeningResult.id == result_id).first()
    if not result:
        raise HTTPException(404, "Result not found")

    now = datetime.now(timezone.utc)
    result.review_status = status
    result.reviewed_at = now

    # Upsert into reviewed_pairs so future screenings skip this pair
    existing = db.query(ReviewedPair).filter(
        ReviewedPair.subject_id == result.subject_id,
        ReviewedPair.bright_uid == result.bright_uid,
    ).first()

    if existing:
        existing.review_status = status
        existing.reviewed_at = now
    else:
        pair = ReviewedPair(
            subject_id=result.subject_id,
            bright_uid=result.bright_uid,
            review_status=status,
            reviewed_at=now,
        )
        db.add(pair)

    db.commit()
    return {"status": "ok", "result_id": result_id, "review_status": status}


@app.get("/api/review-stats")
def review_stats(db: Session = Depends(get_db)):
    total = db.query(func.count(ScreeningResult.id)).scalar()
    tp = db.query(func.count(ScreeningResult.id)).filter(
        ScreeningResult.review_status == "true_positive"
    ).scalar()
    fp = db.query(func.count(ScreeningResult.id)).filter(
        ScreeningResult.review_status == "false_positive"
    ).scalar()
    pending = total - tp - fp

    # Per-tier breakdown
    def _tier_stats(tier):
        t = db.query(func.count(ScreeningResult.id)).filter(ScreeningResult.match_tier == tier).scalar()
        t_tp = db.query(func.count(ScreeningResult.id)).filter(
            ScreeningResult.match_tier == tier, ScreeningResult.review_status == "true_positive"
        ).scalar()
        t_fp = db.query(func.count(ScreeningResult.id)).filter(
            ScreeningResult.match_tier == tier, ScreeningResult.review_status == "false_positive"
        ).scalar()
        return {"total": t, "true_positive": t_tp, "false_positive": t_fp, "pending": t - t_tp - t_fp}

    return {
        "total_matches": total,
        "true_positive": tp,
        "false_positive": fp,
        "pending_review": pending,
        "tier1": _tier_stats("Tier 1"),
        "tier2": _tier_stats("Tier 2"),
    }


# ── Delete a batch ───────────────────────────────────────────────────────────

@app.delete("/api/uploads/{batch_id}")
def delete_batch(batch_id: int, db: Session = Depends(get_db)):
    batch = db.query(UploadBatch).filter(UploadBatch.id == batch_id).first()
    if not batch:
        raise HTTPException(404, "Batch not found")
    db.query(Subject).filter(Subject.batch_id == batch_id).delete()
    db.delete(batch)
    db.commit()
    return {"status": "deleted", "batch_id": batch_id}


# ── Serve frontend ───────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def serve_frontend():
    import os
    html_path = os.path.join(os.path.dirname(__file__), "static", "index.html")
    with open(html_path, "r") as f:
        return f.read()
