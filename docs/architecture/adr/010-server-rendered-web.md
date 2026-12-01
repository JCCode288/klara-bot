# ADR 010 — Server-rendered web for the landing site and dashboard

Status: Open · Source: architecture document §20 (open decision 1)

## Context
The dashboard needs read views, settings and privacy controls. A single-page app would add a
build pipeline and a larger security surface for one maintainer.

## Decision
Server-rendered pages (Jinja2 templates plus htmx for small interactions) are the proposal. The
decision stays open until phase 4 begins; phase 1 ships only `/health` and `/metrics`, so nothing
depends on it yet.

## Consequences
- Whatever is chosen must escape output by default and send a CSP header.
- The legal pages may move to Cloudflare Pages so they stay up when the home server does not
  (open decision 2).
