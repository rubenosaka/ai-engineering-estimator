from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Query

from app.prompts.loader import UnknownPromptVersion, render_estimation_prompt
from app.schemas.estimation import EstimationRequest, EstimationResponse
from app.services.estimation import generate_estimation
from app.services.llm import LanguageModel, LanguageModelError


def create_router(get_language_model: Callable[[], LanguageModel]) -> APIRouter:
    router = APIRouter(tags=["estimations"])
    require_language_model = Depends(get_language_model)

    @router.post("/estimate", response_model=EstimationResponse)
    def create_estimation(
        request: EstimationRequest,
        prompt_version: str = Query(default="v1"),
        language_model: LanguageModel = require_language_model,
    ) -> EstimationResponse:
        try:
            system, user = render_estimation_prompt(request, version=prompt_version)
            estimation = generate_estimation(system, user, language_model)
        except UnknownPromptVersion:
            raise HTTPException(status_code=400, detail="Unknown prompt version") from None
        except LanguageModelError:
            raise HTTPException(status_code=500, detail="Estimation failed") from None
        return EstimationResponse.model_validate(
            {**estimation.model_dump(), "prompt_version": prompt_version}
        )

    return router
