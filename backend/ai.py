"""The only file that calls Claude.

Each call uses the visitor's own API key, passed in for that one request.
The key is never stored or logged.
"""
import os

import anthropic
from pydantic import BaseModel, ValidationError
from typing import TypeVar

DEFAULT_MODEL = "claude-haiku-5-5"


class Reply(BaseModel):
    """One new card, as Claude writes it."""

    kind: str
    text: str


class Replies(BaseModel):
    cards: list[Reply]


class Step(BaseModel):
    """One step of an action plan, as Claude writes it."""

    text: str
    time: str


class Steps(BaseModel):
    steps: list[Step]


Shape = TypeVar("Shape", bound=BaseModel)


class AIError(Exception):
    """A problem worth showing to the visitor, with the HTTP status to send."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


async def ask_claude(prompt: str, api_key: str) -> list[Reply]:
    """Send one prompt and return the cards Claude wrote."""
    return (await _ask(prompt, api_key, Replies)).cards


async def ask_for_steps(prompt: str, api_key: str) -> list[Step]:
    """Send one prompt and return the steps Claude wrote."""
    return (await _ask(prompt, api_key, Steps)).steps


async def _ask(prompt: str, api_key: str, shape: type[Shape]) -> Shape:
    try:
        async with anthropic.AsyncAnthropic(api_key=api_key, timeout=60.0) as client:
            response = await client.messages.parse(
                model=os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL,
                max_tokens=4000,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": prompt}],
                output_format=shape,
            )
    except anthropic.AuthenticationError:
        raise AIError(401, "Claude didn't accept that API key. Check it and try again.") from None
    except anthropic.PermissionDeniedError:
        raise AIError(403, "That API key isn't allowed to use this model.") from None
    except anthropic.RateLimitError:
        raise AIError(429, "Too many requests on that API key. Wait a minute and try again.") from None
    except anthropic.APIStatusError as e:
        if e.status_code >= 500:
            raise AIError(502, "Claude is having trouble right now. Try again soon.") from None
        raise AIError(502, "Claude couldn't run that request. Check that your account has credit.") from None
    except anthropic.APIConnectionError:
        raise AIError(502, "Couldn't reach Claude. Try again soon.") from None
    except (ValidationError, ValueError, TypeError, AttributeError):
        raise AIError(502, "Claude's reply couldn't be read. Try again.") from None

    if response.stop_reason == "refusal":
        raise AIError(422, "Claude declined to answer that one. Try rewording your cards.")
    if response.parsed_output is None:
        raise AIError(502, "Claude's reply was cut short. Try again.")
    return response.parsed_output
