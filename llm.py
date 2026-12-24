"""Small Groq helper shared by the planner, the reranker and the answer step."""

import os
import time

MAX_RETRY_WAIT = 10  # the longest rate-limit wait, in seconds, that we sit out


class RateLimited(Exception):
    """retry_after: seconds Groq asked us to wait, or None if it did not say."""

    def __init__(self, retry_after=None):
        super().__init__()
        self.retry_after = retry_after


def _retry_after(error):
    try:
        return float(error.response.headers.get("retry-after"))
    except (AttributeError, TypeError, ValueError):
        return None


class GroqFailed(Exception):
    pass


class CutOff(GroqFailed):
    """The reply reached the token cap. JSON mode can still close it into valid JSON with
    whole parts missing, so it must not be used."""


class MissingKey(GroqFailed):
    pass


def api_key() -> str:
    """Groq key from Streamlit secrets, falling back to the environment.

    The value is never printed or logged.
    """
    try:
        import streamlit as st

        key = st.secrets.get("GROQ_API_KEY")
        if key:
            return str(key)
    except Exception:
        pass
    key = os.environ.get("GROQ_API_KEY")
    if key:
        return str(key)
    raise MissingKey()


def have_key() -> bool:
    try:
        api_key()
        return True
    except MissingKey:
        return False


def chat_json(model: str, messages: list, params: dict, timeout: float = 60) -> str:
    """Call Groq chat completions and return the raw text.

    If the API rejects one of the optional params, only that param is removed and
    the call is retried. Raises RateLimited on HTTP 429 and GroqFailed otherwise.
    """
    import groq as groq_lib
    from groq import Groq

    client = Groq(api_key=api_key(), max_retries=0, timeout=timeout)
    params = dict(params)
    for _ in range(len(params) + 1):
        try:
            resp = client.chat.completions.create(model=model, messages=messages, **params)
            if resp.choices[0].finish_reason == "length":
                raise CutOff()
            return resp.choices[0].message.content or ""
        except GroqFailed:
            raise
        except groq_lib.RateLimitError as e:
            raise RateLimited(_retry_after(e)) from e
        except groq_lib.BadRequestError as e:
            msg = str(e).lower()
            bad = [p for p in params if p in msg]
            if not bad:
                raise GroqFailed() from e
            params.pop(bad[0])  # remove only the rejected parameter, retry
        except groq_lib.APIStatusError as e:
            if getattr(e, "status_code", None) == 429:
                raise RateLimited(_retry_after(e)) from e
            raise GroqFailed() from e
        except Exception as e:  # network errors etc.
            raise GroqFailed() from e
    raise GroqFailed()


def _wait_or_raise(e: RateLimited) -> None:
    if e.retry_after is None or e.retry_after > MAX_RETRY_WAIT:
        raise e
    time.sleep(e.retry_after + 0.5)


def retry_once(call):
    """Run call(); if it fails, run it once more, after the wait Groq asked for if that is
    short. A long rate limit is raised at once. When the first try failed for another reason, a
    short rate limit on the second is waited out too: that request never reached the model."""
    try:
        return call()
    except MissingKey:
        raise
    except RateLimited as e:
        _wait_or_raise(e)
        return call()
    except Exception:
        pass
    try:
        return call()
    except RateLimited as e:
        _wait_or_raise(e)
    return call()
