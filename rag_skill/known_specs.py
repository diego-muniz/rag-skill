"""Canonical spec locations for APIs whose docs site does not link one.

Some large vendors render their reference from a spec they never expose next to
the docs — it lives in a public repo or a separate host instead. Discovery cannot
infer that, so these are recorded here. Every entry was fetched and parsed before
being added; the operation counts in the comments are what each URL returned.

This is a convenience layer, not a requirement: `--spec URL` does the same thing
for any site, and discovery runs first, so a spec the site *does* publish always
wins over an entry here.
"""
from __future__ import annotations

from urllib.parse import urlparse

# host suffix -> spec URLs, most useful first.
KNOWN_SPECS: dict[str, tuple[str, ...]] = {
    "stripe.com": (  # 589 operations
        "https://raw.githubusercontent.com/stripe/openapi/master/openapi/spec3.json",
    ),
    "docs.github.com": (  # 1220 operations
        "https://raw.githubusercontent.com/github/rest-api-description/main/"
        "descriptions/api.github.com/api.github.com.json",
    ),
    "platform.openai.com": (  # 288 operations
        "https://raw.githubusercontent.com/openai/openai-openapi/master/openapi.yaml",
    ),
    "api.slack.com": (  # 174 operations
        "https://raw.githubusercontent.com/slackapi/slack-api-specs/master/"
        "web-api/slack_web_openapi_v2.json",
    ),
    "twilio.com": (  # 197 + 58 operations
        "https://raw.githubusercontent.com/twilio/twilio-oai/main/spec/json/"
        "twilio_api_v2010.json",
        "https://raw.githubusercontent.com/twilio/twilio-oai/main/spec/json/"
        "twilio_messaging_v1.json",
    ),
    "docs.digitalocean.com": (  # 659 operations
        "https://api-engineering.nyc3.digitaloceanspaces.com/spec-ci/DigitalOcean-public.v2.yaml",
    ),
    "plaid.com": (  # 335 operations
        "https://raw.githubusercontent.com/plaid/plaid-openapi/master/2020-09-14.yml",
    ),
    "developer.squareup.com": (  # 334 operations
        "https://raw.githubusercontent.com/square/connect-api-specification/master/api.json",
    ),
    "docs.sentry.io": (  # 223 operations
        "https://raw.githubusercontent.com/getsentry/sentry-api-schema/main/openapi-derefed.json",
    ),
    "developer.spotify.com": (  # 97 operations (community-maintained, tracks the docs)
        "https://raw.githubusercontent.com/sonallux/spotify-web-api/main/"
        "fixed-spotify-open-api.yml",
    ),
    "docs.gitlab.com": (  # 1148 operations (Swagger 2.0)
        "https://gitlab.com/gitlab-org/gitlab/-/raw/master/doc/api/openapi/openapi_v2.yaml",
    ),
    "supabase.com": (  # 170 operations
        "https://api.supabase.com/api/v1-json",
    ),
    "developer.paypal.com": (  # 9 + 8 operations (PayPal splits one spec per product)
        "https://raw.githubusercontent.com/paypal/paypal-rest-api-specifications/main/"
        "openapi/checkout_orders_v2.json",
        "https://raw.githubusercontent.com/paypal/paypal-rest-api-specifications/main/"
        "openapi/payments_payment_v2.json",
    ),
    "docs.adyen.com": (  # 28 operations (Checkout; Adyen publishes one spec per service)
        "https://raw.githubusercontent.com/Adyen/adyen-openapi/main/json/CheckoutService-v71.json",
    ),
}

# Hosts that publish a *catalog* of specs rather than a single spec.
KNOWN_CATALOGS: dict[str, str] = {
    "developers.hubspot.com": "https://api.hubspot.com/public/api/spec/v1/specs",
}


def _match(host: str, table: dict) -> object | None:
    host = host.lower().split(":")[0]
    for suffix, value in table.items():
        if host == suffix or host.endswith("." + suffix):
            return value
    return None


def known_specs_for(url: str) -> list[str]:
    return list(_match(urlparse(url).netloc, KNOWN_SPECS) or ())


def known_catalog_for(url: str) -> str | None:
    return _match(urlparse(url).netloc, KNOWN_CATALOGS)  # type: ignore[return-value]
