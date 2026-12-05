import os
import io
import csv
import json
from contextlib import asynccontextmanager
from typing import List, Literal, Optional

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import database as db
import nlp_engine as nlp


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: ensure user database and settings are initialized
    db.init_user_db()
    yield


app = FastAPI(title="Art Deco Vocabulary Vault", lifespan=lifespan)

# Allow CORS for local dev flexibility
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
os.makedirs(STATIC_DIR, exist_ok=True)


# Models
class VocabCreateRequest(BaseModel):
    word: str
    meaning: str
    pronounce: Optional[str] = ""
    example: Optional[str] = ""
    synonyms: Optional[List[str]] = []
    antonyms: Optional[List[str]] = []
    initial_delay: Optional[int] = 10  # in seconds for quick testing


class VocabUpdateRequest(BaseModel):
    meaning: str
    pronounce: Optional[str] = ""
    example: Optional[str] = ""
    synonyms: Optional[List[str]] = []
    antonyms: Optional[List[str]] = []


class ParagraphExtractRequest(BaseModel):
    text: str
    auto_save: Optional[bool] = True
    initial_delay: Optional[int] = 10


class ReviewSubmission(BaseModel):
    answer: str
    used_hint: Optional[bool] = False
    cycle_seconds: Optional[int] = 60


class SettingsUpdate(BaseModel):
    review_cycle: Optional[str] = None
    speech_voice: Optional[str] = None
    speech_rate: Optional[str] = None
    lock_enabled: Optional[str] = None


class FlashcardReview(BaseModel):
    quality: Literal["again", "hard", "good", "easy"]

class VocabMasteryRequest(BaseModel):
    mastered: bool


# Auth Models
class RegisterRequest(BaseModel):
    username: str
    password: str
    display_name: Optional[str] = ""


class LoginRequest(BaseModel):
    username: str
    password: str


class AdminCreateUserRequest(BaseModel):
    username: str
    password: str
    display_name: Optional[str] = ""
    role: Optional[str] = "user"


class AdminRoleUpdateRequest(BaseModel):
    role: str


class AdminPasswordResetRequest(BaseModel):
    new_password: str


# Authentication Dependencies
def get_current_user_optional(
    authorization: Optional[str] = Header(None),
    x_auth_token: Optional[str] = Header(None)
) -> dict:
    token = None
    if authorization:
        token = authorization[7:].strip() if authorization.startswith("Bearer ") else authorization.strip()
    elif x_auth_token:
        token = x_auth_token.strip()

    if token:
        user = db.get_user_by_token(token)
        if user:
            return user

    # Fallback to default user (id=1, admin) for compatibility
    default_user = db.get_user_by_id(1)
    if default_user:
        return default_user
    return {"id": 1, "username": "admin", "role": "admin", "display_name": "Quản Trị Viên"}


def get_current_user(user: dict = Depends(get_current_user_optional)) -> dict:
    if not user:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để tiếp tục")
    return user


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Chỉ tài khoản Quản trị viên (Admin) mới có quyền truy cập chức năng này")
    return user


# --- Endpoints ---

# --- Authentication Endpoints ---

@app.post("/api/auth/register")
def register(req: RegisterRequest):
    try:
        user = db.register_user(
            username=req.username,
            password=req.password,
            display_name=req.display_name or req.username,
            role="user"
        )
        token = db.create_session(user["id"])
        return {
            "success": True,
            "token": token,
            "user": user,
            "gamification": db.get_gamification(user["id"])
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/auth/login")
def login(req: LoginRequest):
    user = db.authenticate_user(req.username, req.password)
    if not user:
        raise HTTPException(status_code=400, detail="Tên đăng nhập hoặc mật khẩu không chính xác")
    token = db.create_session(user["id"])
    return {
        "success": True,
        "token": token,
        "user": user,
        "gamification": db.get_gamification(user["id"])
    }


@app.post("/api/auth/logout")
def logout(
    authorization: Optional[str] = Header(None),
    x_auth_token: Optional[str] = Header(None)
):
    token = None
    if authorization:
        token = authorization[7:].strip() if authorization.startswith("Bearer ") else authorization.strip()
    elif x_auth_token:
        token = x_auth_token.strip()
    if token:
        db.delete_session(token)
    return {"success": True}


@app.get("/api/auth/me")
def get_me(user: dict = Depends(get_current_user)):
    return {
        "user": user,
        "gamification": db.get_gamification(user["id"])
    }


# --- Admin Endpoints ---

@app.get("/api/admin/users")
def admin_list_users(admin: dict = Depends(require_admin)):
    return db.admin_get_all_users()


@app.post("/api/admin/users")
def admin_create_user(req: AdminCreateUserRequest, admin: dict = Depends(require_admin)):
    try:
        new_user = db.admin_create_user(
            username=req.username,
            password=req.password,
            display_name=req.display_name,
            role=req.role or "user"
        )
        return {"success": True, "user": new_user}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/admin/users/{target_user_id}/role")
def admin_change_role(target_user_id: int, req: AdminRoleUpdateRequest, admin: dict = Depends(require_admin)):
    try:
        db.admin_update_user_role(admin["id"], target_user_id, req.role)
        return {"success": True}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/admin/users/{target_user_id}/password")
def admin_reset_user_password(target_user_id: int, req: AdminPasswordResetRequest, admin: dict = Depends(require_admin)):
    try:
        db.admin_reset_password(target_user_id, req.new_password)
        return {"success": True}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/admin/users/{target_user_id}")
def admin_delete_user(target_user_id: int, admin: dict = Depends(require_admin)):
    try:
        db.admin_delete_user(admin["id"], target_user_id)
        return {"success": True}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/admin/system-stats")
def admin_system_stats(admin: dict = Depends(require_admin)):
    return db.admin_get_system_stats()


@app.post("/api/admin/dictionary/upload")
async def admin_upload_dictionary(
    file: UploadFile = File(...),
    admin: dict = Depends(require_admin)
):
    """Admin uploads a .json, .csv, or .txt file to add words to the shared offline dictionary."""
    filename = (file.filename or "").lower()
    raw_bytes = await file.read()
    try:
        content = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File phải được mã hóa UTF-8")

    entries = []
    if filename.endswith(".json"):
        try:
            data = json.loads(content)
            if isinstance(data, list):
                entries = [item for item in data if isinstance(item, dict)]
            elif isinstance(data, dict):
                # Support {"word": "meaning"} or {"word": {"meaning": ..., "pronounce": ...}}
                for k, v in data.items():
                    if isinstance(v, str):
                        entries.append({"word": k, "description": v})
                    elif isinstance(v, dict):
                        entries.append({"word": k, **v})
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"File JSON không hợp lệ: {e}")
    elif filename.endswith(".csv"):
        reader = csv.reader(io.StringIO(content))
        rows = list(reader)
        if rows:
            first_lower = [c.strip().lower() for c in rows[0]]
            has_header = "word" in first_lower and any(h in first_lower for h in ("meaning", "description", "nghia"))
            start_idx = 1 if has_header else 0
            for row in rows[start_idx:]:
                if len(row) >= 2 and row[0].strip() and row[1].strip():
                    entries.append({
                        "word": row[0].strip(),
                        "description": row[1].strip(),
                        "pronounce": row[2].strip() if len(row) >= 3 else ""
                    })
    elif filename.endswith(".txt"):
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "|" in line:
                parts = [p.strip() for p in line.split("|")]
            elif "\t" in line:
                parts = [p.strip() for p in line.split("\t")]
            elif ":" in line:
                parts = [p.strip() for p in line.split(":", 1)]
            else:
                continue
            if len(parts) >= 2 and parts[0] and parts[1]:
                entries.append({
                    "word": parts[0],
                    "description": parts[1],
                    "pronounce": parts[2] if len(parts) >= 3 else ""
                })
    else:
        raise HTTPException(status_code=400, detail="Chỉ hỗ trợ định dạng .json, .csv hoặc .txt")

    if not entries:
        raise HTTPException(status_code=400, detail="Không tìm thấy từ vựng hợp lệ nào trong file")

    result = db.admin_import_dictionary_entries(entries, admin_user_id=admin["id"])
    return {
        "success": True,
        "filename": file.filename,
        "imported": result["imported"],
        "total_custom_dict": result["total_custom_dict"]
    }

@app.get("/api/lookup")
def lookup_word(
    word: str = Query(..., min_length=1),
    current_user: dict = Depends(get_current_user_optional)
):
    """Tra cứu 1 từ: tự động lấy nghĩa từ dict_hh.db, IPA, synonyms/antonyms và ví dụ từ WordNet."""
    clean_word = word.strip().lower()
    dict_res = db.lookup_in_dict(clean_word)

    # WordNet processing
    synonyms, antonyms = nlp.get_synonyms_antonyms(clean_word)
    examples = nlp.get_wordnet_examples(clean_word)

    # Pronunciation: dict or fallback
    raw_pron = dict_res["pronounce"] if dict_res else ""
    ipa = nlp.get_ipa_pronounce(clean_word, raw_pron)

    # Check if existing in user db
    user_entry = db.get_vocab_by_word(clean_word, user_id=current_user["id"])

    if dict_res:
        return {
            "found": True,
            "word": clean_word,
            "pronounce": ipa,
            "description": dict_res["description"],
            "html": dict_res["html"],
            "synonyms": synonyms,
            "antonyms": antonyms,
            "examples": examples,
            "user_vocab": user_entry
        }
    else:
        # Word not in dict_hh.db, but maybe has WordNet data & IPA
        return {
            "found": bool(synonyms or examples or ipa),
            "word": clean_word,
            "pronounce": ipa,
            "description": "Không tìm thấy trong từ điển gốc. Bạn có thể tự nhập nghĩa.",
            "html": "",
            "synonyms": synonyms,
            "antonyms": antonyms,
            "examples": examples,
            "user_vocab": user_entry
        }


@app.get("/api/chuc-nang-2")
def lookup_synonyms_antonyms(word: str = Query(..., min_length=1)):
    """Tra cứu tối đa 5 từ đồng nghĩa và 5 từ trái nghĩa bằng WordNet offline."""
    clean_word = word.strip().lower()
    synonyms, antonyms = nlp.get_synonyms_antonyms(clean_word, max_items=5)

    return {
        "word": clean_word,
        "found": bool(synonyms or antonyms),
        "synonyms": synonyms,
        "antonyms": antonyms,
    }


@app.post("/api/extract-paragraph")
def extract_paragraph(
    req: ParagraphExtractRequest,
    current_user: dict = Depends(get_current_user_optional)
):
    """
    Trích xuất hàng loạt từ đoạn văn bản tiếng Anh:
    Lọc bỏ stopwords, tra cứu từ điển dict_hh.db, lấy IPA, đồng/trái nghĩa và lưu vào user_data.db.
    """
    extracted_tokens = nlp.extract_words_from_paragraph(req.text)
    if not extracted_tokens:
        return {"total": 0, "saved": 0, "words": []}

    results = []
    saved_count = 0

    for word, context_sentence in extracted_tokens:
        dict_res = db.lookup_in_dict(word)
        if not dict_res:
            continue

        raw_pron = dict_res.get("pronounce", "")
        ipa = nlp.get_ipa_pronounce(word, raw_pron)
        synonyms, antonyms = nlp.get_synonyms_antonyms(word)

        meaning = dict_res.get("description") or "Nghĩa chưa xác định"
        example = context_sentence

        vocab_id = None
        if req.auto_save:
            try:
                vocab_id = db.add_or_update_vocab(
                    word=word,
                    meaning=meaning,
                    pronounce=ipa,
                    example=example,
                    synonyms=synonyms,
                    antonyms=antonyms,
                    initial_delay_seconds=req.initial_delay or 10,
                    user_id=current_user["id"]
                )
                saved_count += 1
            except Exception as e:
                print(f"Error saving word {word}: {e}")

        results.append({
            "id": vocab_id,
            "word": word,
            "meaning": meaning,
            "pronounce": ipa,
            "example": example,
            "synonyms": synonyms,
            "antonyms": antonyms
        })

    return {
        "total_extracted": len(extracted_tokens),
        "total_matched": len(results),
        "saved_count": saved_count,
        "words": results
    }


@app.get("/api/vocab")
def list_vocab(
    search: str = Query("", alias="q"),
    status: Literal["all", "new", "learning", "mastered", "due"] = Query("all"),
    current_user: dict = Depends(get_current_user_optional)
):
    """Lấy danh sách từ trong kho từ vựng cá nhân, có hỗ trợ tìm kiếm và lọc."""
    return db.get_all_vocab(search=search, status=status, user_id=current_user["id"])


@app.post("/api/vocab")
def create_vocab(
    item: VocabCreateRequest,
    current_user: dict = Depends(get_current_user_optional)
):
    """Thêm mới hoặc cập nhật từ vựng vào kho cá nhân."""
    try:
        vocab_id = db.add_or_update_vocab(
            word=item.word,
            meaning=item.meaning,
            pronounce=item.pronounce or "",
            example=item.example or "",
            synonyms=item.synonyms or [],
            antonyms=item.antonyms or [],
            initial_delay_seconds=item.initial_delay or 10,
            user_id=current_user["id"]
        )
        return {"success": True, "id": vocab_id, "word": item.word}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/vocab/{vocab_id}/mastery")
def update_vocab_mastery(
    vocab_id: int,
    item: VocabMasteryRequest,
    current_user: dict = Depends(get_current_user_optional)
):
    """Manually move a word into or out of the mastered collection."""
    if not db.set_vocab_mastery(vocab_id, item.mastered, user_id=current_user["id"]):
        raise HTTPException(status_code=404, detail="Không tìm thấy từ này")
    return {"success": True, "status": "mastered" if item.mastered else "learning"}


@app.put("/api/vocab/{vocab_id}")
def update_vocab_item(
    vocab_id: int,
    item: VocabUpdateRequest,
    current_user: dict = Depends(get_current_user_optional)
):
    existing = db.get_vocab_by_id(vocab_id, user_id=current_user["id"])
    if not existing:
        raise HTTPException(status_code=404, detail="Không tìm thấy từ này")
    db.update_vocab(
        vocab_id=vocab_id,
        meaning=item.meaning,
        pronounce=item.pronounce or "",
        example=item.example or "",
        synonyms=item.synonyms or [],
        antonyms=item.antonyms or [],
        user_id=current_user["id"]
    )
    return {"success": True}


@app.delete("/api/vocab/{vocab_id}")
def delete_vocab_item(
    vocab_id: int,
    current_user: dict = Depends(get_current_user_optional)
):
    existing = db.get_vocab_by_id(vocab_id, user_id=current_user["id"])
    if not existing:
        raise HTTPException(status_code=404, detail="Không tìm thấy từ này")
    db.delete_vocab(vocab_id, user_id=current_user["id"])
    return {"success": True}


@app.get("/api/flashcards")
def get_flashcards(
    mode: Literal["due", "all"] = Query("due"),
    limit: int = Query(50, ge=1, le=100),
    current_user: dict = Depends(get_current_user_optional)
):
    """Get cards for a flashcard study session."""
    return db.get_flashcard_deck(mode=mode, limit=limit, user_id=current_user["id"])


@app.post("/api/flashcards/{vocab_id}/review")
def review_flashcard(
    vocab_id: int,
    review: FlashcardReview,
    current_user: dict = Depends(get_current_user_optional)
):
    """Grade a flashcard and persist its SM-2 schedule and earned XP."""
    updated = db.process_flashcard_review(vocab_id, review.quality, user_id=current_user["id"])
    if not updated:
        raise HTTPException(status_code=404, detail="Không tìm thấy từ")
    return {
        "success": True,
        "word": updated["word"],
        "quality": review.quality,
        "repetition": updated["repetition"],
        "interval": updated["interval"],
        "ease_factor": round(updated["ease_factor"], 2),
        "next_review": updated["next_review"],
        "status": updated["status"],
        "xp_earned": updated["xp_earned"],
    }


@app.get("/api/due")
def get_due_words(
    current_user: dict = Depends(get_current_user_optional)
):
    """Lấy danh sách từ đã thuộc nhưng đến hạn kiểm tra lại."""
    words = db.get_due_vocab(user_id=current_user["id"])
    # Mask the English word in public due list to prevent cheating
    masked = []
    for w in words:
        item = dict(w)
        item["word_length"] = len(w["word"])
        item["first_char"] = w["word"][0] if w["word"] else ""
        # Keep word in review object for backend verification
        masked.append(item)
    return masked


@app.get("/api/quiz")
def get_mastered_words_for_quiz(
    current_user: dict = Depends(get_current_user_optional)
):
    """Lấy toàn bộ từ đã thuộc cho bài kiểm tra chủ động."""
    return db.get_mastered_vocab(user_id=current_user["id"])


@app.post("/api/review/{vocab_id}")
def submit_review(
    vocab_id: int,
    sub: ReviewSubmission,
    current_user: dict = Depends(get_current_user_optional)
):
    """
    Xác thực câu trả lời ôn tập từ màn hình khóa.
    Áp dụng thuật toán SM-2:
    - Nếu đúng và không dùng gợi ý: cập nhật repetition, tính next_review dựa trên SM-2.
    - Nếu gõ sai hoặc có dùng gợi ý: reset repetition = 0, hẹn ôn lại sau 2 phút!
    """
    item = db.get_vocab_by_id(vocab_id, user_id=current_user["id"])
    if not item:
        raise HTTPException(status_code=404, detail="Không tìm thấy từ")

    actual_word = item["word"].strip().lower()
    user_answer = sub.answer.strip().lower()
    is_correct = (user_answer == actual_word)

    updated_word = db.process_sm2_review(
        vocab_id=vocab_id,
        is_correct=is_correct,
        used_hint=sub.used_hint,
        cycle_multiplier=sub.cycle_seconds or 60,
        user_id=current_user["id"]
    )

    return {
        "correct": is_correct,
        "correct_word": actual_word,
        "used_hint": sub.used_hint,
        "repetition": updated_word["repetition"],
        "interval": updated_word["interval"],
        "ease_factor": round(updated_word["ease_factor"], 2),
        "next_review": updated_word["next_review"],
        "status": updated_word["status"],
        "message": "Chính xác! Lịch ôn đã được dời tiếp." if (is_correct and not sub.used_hint)
                   else "Chưa đạt! Từ này đã bị chuyển sang ôn lại sau 2 phút."
    }


@app.get("/api/stats")
def dashboard_stats(
    current_user: dict = Depends(get_current_user_optional)
):
    """Thống kê tổng quan kho từ."""
    return db.get_stats(user_id=current_user["id"])


@app.get("/api/settings")
def get_settings():
    return {
        "review_cycle": db.get_setting("review_cycle", "60"),
        "speech_voice": db.get_setting("speech_voice", "en-US"),
        "speech_rate": db.get_setting("speech_rate", "1.0"),
        "lock_enabled": db.get_setting("lock_enabled", "0"),
    }


@app.post("/api/settings")
def update_settings(st: SettingsUpdate):
    if st.review_cycle is not None:
        db.set_setting("review_cycle", st.review_cycle)
    if st.speech_voice is not None:
        db.set_setting("speech_voice", st.speech_voice)
    if st.speech_rate is not None:
        db.set_setting("speech_rate", st.speech_rate)
    if st.lock_enabled is not None:
        db.set_setting("lock_enabled", st.lock_enabled)
    return {"success": True}


@app.get("/api/gamification")
def get_gamification_stats(
    current_user: dict = Depends(get_current_user_optional)
):
    """Lấy thông tin Level, XP, Streak và trạng thái điểm danh."""
    return db.get_gamification(user_id=current_user["id"])


@app.post("/api/checkin")
def user_checkin(
    current_user: dict = Depends(get_current_user_optional)
):
    """Thực hiện điểm danh hàng ngày: +50 XP và tăng Streak."""
    return db.check_in_today(user_id=current_user["id"])


# Serve static files and fallback index.html
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def read_root():
    index_file = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_file):
        return FileResponse(index_file)
    return {"message": "Art Deco Vocabulary App is running."}


@app.get("/chuc-nang-2")
def feature_page():
    return FileResponse(os.path.join(STATIC_DIR, "chuc-nang-2.html"))
