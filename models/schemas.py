from pydantic import BaseModel

class RegisterRequest(BaseModel):
    name: str  # full name
    email: str
    password: str
    phone_number: str | None = None
    role: str | None = "USER"
    preferred_language: str | None = None
    user_relation: str | None = None

class LoginRequest(BaseModel):
    email: str
    password: str

class ChatRequest(BaseModel):
    user_id: str | None = None
    phone_number: str | None = None
    message: str
    language: str = "en"

class AnswerItem(BaseModel):
    question_key: str
    selected_options: list[str]

class UserAnswersRequest(BaseModel):
    user_id: str
    answers: list[AnswerItem]

class UpdateRelationRequest(BaseModel):
    user_id: str
    relation: str

class UpdatePreferredLanguageRequest(BaseModel):
    user_id: str
    preferred_language: str
