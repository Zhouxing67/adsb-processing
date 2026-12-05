"""HTTP routes for archived matching issues (public.match_issues)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from .issues_service import MatchIssueService
from .schemas import (
    MatchIssueKeysRequest,
    MatchIssueListResponse,
    MatchIssueMutationResponse,
)


def build_match_issues_router(issues_service: MatchIssueService) -> APIRouter:
    router = APIRouter()

    @router.get("/api/match-issues")
    def match_issues_list() -> MatchIssueListResponse:
        return MatchIssueListResponse.model_validate(issues_service.list_issue_keys())

    @router.post("/api/match-issues")
    def add_match_issues(item: MatchIssueKeysRequest) -> MatchIssueMutationResponse:
        try:
            return MatchIssueMutationResponse.model_validate(
                issues_service.add_issues(item.flight_keys, reason=item.reason)
            )
        except KeyError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error

    @router.post("/api/match-issues/remove")
    def remove_match_issues(item: MatchIssueKeysRequest) -> MatchIssueMutationResponse:
        try:
            return MatchIssueMutationResponse.model_validate(
                issues_service.remove_issues(item.flight_keys)
            )
        except KeyError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error

    return router
