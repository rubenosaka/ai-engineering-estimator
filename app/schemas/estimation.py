from pydantic import BaseModel, Field


class EstimationRequest(BaseModel):
    transcription: str = Field(min_length=1)


class TokenUsageResponse(BaseModel):
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cached_tokens: int = 0
    cache_write_tokens: int = 0


class EstimationResponse(BaseModel):
    estimation: str
    model: str
    provider: str
    usage: TokenUsageResponse
