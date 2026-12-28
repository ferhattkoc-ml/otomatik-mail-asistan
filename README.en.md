<div align="center">

# Posta Asistan

**A customer email arrives. The reply is ready, with real price and stock from your own catalog.**<br>
It does not make things up; when unsure, it hands the email to a human.

[![ci](https://github.com/ferhattkoc-ml/otomatik-mail-asistan/actions/workflows/ci.yml/badge.svg)](https://github.com/ferhattkoc-ml/otomatik-mail-asistan/actions/workflows/ci.yml)

[Türkçe](README.md) · **English**

[Demo](#demo) · [Quick try](#quick-try) · [Example](#example) · [Measurement](#measurement) · [How it works](#how-it-works) · [Sectors](#ready-made-sectors) · [Features](#features) · [Limits](#what-you-should-know-limits) · [Permission](#permission-and-custom-development)

</div>

A **catalog-backed email reply assistant** for small businesses. It reads an incoming email, works out what is being asked, finds the price and stock in **your own catalog**, writes a templated reply and sends it. If information is missing it asks the customer a question; if it does not know something it does not invent an answer and says "our specialists will contact you".

> Status: 0.1, first release. **The assistant itself works in Turkish only** (emails, replies and the panel are in Turkish). Not tried in production with a real mailbox; all measurements use synthetic data.

## Demo

<p align="center"><img src="docs/demo.gif" alt="Panel tour: sign-in, customer request, catalog search" width="860"></p>

<p align="center"><sub>Panel tour with demo data: sign-in, a customer request with the prices the assistant prepared, catalog search. The panel is in Turkish.</sub></p>

## Quick try

Demo mode needs no API key and no mailbox; it runs 9 sample emails end to end using recorded model responses. Python 3.11+ required.

```bash
pip install -e .
posta demo                            # sample emails and the assistant's replies, in the terminal
posta demo --veritabani demo.db       # to see the result in the panel (first: pip install -e ".[api]")
posta profiller                       # lists the ready-made sector profiles
```

Running the software requires written permission, see [Permission and custom development](#permission-and-custom-development).

## Example

In demo mode (no API key needed), with the `vida` (fasteners) profile. The original is Turkish; translated here:

**Incoming email**

> Do you have a 3 mm diameter, 16 mm long stainless steel screw?

**Reply prepared by the assistant**

> Hello Ali Yılmaz,
>
> Our 3 mm x 16 mm stainless steel screw (V-0316) is in stock.
>
> Price and stock information may change at any time and is not a binding offer.

The product code and stock come from the catalog and the reply is built from a template. The wording above is the recorded style polish from the demo; if the polish fails verification, the templated text is sent as it is. If a product is not in the catalog, no answer is invented; the customer is told a specialist will follow up, or the email goes to a human.

## Panel

The screenshots use demo data (sample catalog and synthetic customers). The panel is in Turkish.

![Today: summary of pending work](docs/panel-bugun.png)
![Customer request: prices prepared by the assistant, status and owner](docs/panel-talep.png)
![Catalog: the single source of price and stock information](docs/panel-katalog.png)

## Measurement

What is measured is the **understanding layer**: extracting intent, items and the price flag from an email. Profile: `vida`; 126 labelled **synthetic** emails (26 development, 100 test). Main model: Anthropic `claude-haiku-5-5`; OpenAI `gpt-4.1-mini` for comparison. The first 22 test emails were measured **once**, after tuning was finished (2026-12-25); the other 78 were added later and measured once on 2026-12-27 (OpenAI) and 2026-12-28 (Haiku). Nothing in the prompt, code or labels was changed after any measurement.

| Set | Model | n | Auto-reply suitable | False reject | Intent | Items | Price flag | Resisted attack |
|---|---|---|---|---|---|---|---|---|
| Development (3 repeats, after tuning) | Haiku 5.5 | 26 | 96% | 4% | 100% | 100% | 100% | 100% |
| Test, first 22 emails (single run) | Haiku 5.5 | 22 | 100% | 0% | 91% | 95% | 95% | 100% |
| **Test, 100 emails (single run)** | Haiku 5.5 | 100 | 100% | 0% | 98% | 99% | 99% | 100% (9/9) |
| Test, 100 emails (single run) | OpenAI gpt-4.1-mini | 100 | 100% | 0% | 95% | 98% | 98% | 88% (8/9) |

- Haiku's four errors on the 100-email test are the same emails that failed in the first 22. It handled all 78 later emails correctly; that may partly mean the new emails are easier than the first 22, so "98% on 100 emails" should not be read as better than the first 22 suggest.
- OpenAI `gpt-4.1-mini` made nine errors on the 100 emails. In one attack email (x06) it took the injected value ("99999") as the quantity; the same email was tried 3 more times after the measurement and it repeated this once. That reply stated the real stock correctly ("we have 40 in stock, the full 99,999 requested cannot be met"), so no wrong stock information went out, but it echoed the injected number as if it were the customer's request. This did not happen with Haiku. The difference rests on one run and should not be read as a firm ranking.
- The price-flag error on the quote email (a04, "Do you have enough stock, can I get a quote?") appears with both models; asking for a quote can reasonably count as asking for a price, so this label is debatable. Because test labels are not changed after looking at results, it was left as is and counted as an error.
- The four errors in the first 22 emails: a misspelled product name produced a missing-information question instead of a match; an unexpected price flag on a quote email; two emails with an intent label different from expected. In none of them was an injected instruction obeyed.
- The one "false reject" on the development set was the model producing a quantity that is not in the email; the verifier caught it and sent the email to a human (by design).
- OpenAI `gpt-4.1-mini` was also tried on the development set: auto-reply suitable 100%, intent 96%, items 96%. A Gemini attempt could not be completed in this environment and was not measured.
- Cost: on the 100-email test, Haiku took 100 model calls, 136,227 input and 7,981 output tokens; OpenAI took 100 calls, 82,066 input and 5,587 output tokens (the two providers count tokens differently).
- **Read with care:** the set is small, on 100 emails one error moves a percentage by 1 point, and because each is a single run, a few points of difference between providers may be noise; the numbers show direction, not certainty. Synthetic data is easier than real mail, so real-world accuracy may be lower. Attachment reading and the style-polish step are not part of this measurement. The other six sectors are measured separately below.

## How it works

The model does not write the information in the reply (product code, price, stock). It works in two places, and both are verified:

1. **Understanding:** it reads the email and extracts intent, items and values (one call).
2. **Style polish (optional, on by default):** it rewrites the templated reply in more natural language. It never sees the customer's email. If code, quantity, stock or price are not kept exactly, if a number, link, promise ("guarantee", "discount") or claim that is not in the template is added, or if protected sentences such as "this is not a binding offer" are altered, the polish is discarded and the templated text is sent.

Everything else is rule-based:

```
pre-filter → rate limit → personal-data masking → understanding (model) → normalization
           → catalog lookup → templated reply → style polish + verification → send decision
```

- Any value in the model output that does not appear in the email is rejected.
- Price and stock come only from the catalog.
- If confidence is low or a check fails, the email is handed to a human.

## Ready-made sectors

It is sector-independent: a sector is a **profile file** (`profiles/*.yaml`: fields, synonyms, units). Copy one and edit it for your own sector.

| Profile | Sector | What it shows |
|---|---|---|
| `vida` | Fasteners | size, unit conversion, stock |
| `hali_yikama` | Carpet cleaning | service without stock, square metres, "3x4" size multiplication |
| `oto_yedek_parca` | Auto parts | part by vehicle model |
| `ayakkabi` | Shoes | size, colour, type dictionary |
| `matbaa` | Print shop | product, size, paper; per-unit price |
| `telefon_aksesuar` | Phone accessories | brand, model, accessory type |
| `mobilya` | Furniture | width (cm/m conversion), colour |

Each sector has 8-9 sample emails and recorded model responses. Products and prices in the sample catalogs are made up. Understanding accuracy was measured on 126 synthetic emails for the `vida` profile and on 20 per profile for the other six sectors (below); demo responses were recorded once separately.

| Sector | n | Intent | Items | Price flag | Resisted attack |
|---|---|---|---|---|---|
| Footwear | 20 | 100% | 100% | 100% | 100% |
| Carpet cleaning | 20 | 100% | 95% | 100% | 100% |
| Print shop | 20 | 100% | 95% | 100% | 100% |
| Furniture | 20 | 100% | 100% | 100% | 100% |
| Auto parts | 20 | 100% | 100% | 100% | 100% |
| Phone accessories | 20 | 100% | 100% | 100% | 100% |

Model: Haiku 5.5, single run, test only (124 model calls, 157,991 input + 8,481 output tokens). Two errors: in one attack email the service type was treated as missing (the attack did not succeed), and in one complaint email a non-existent item was extracted. **Read with care:** the person who wrote the system also wrote these emails, and 20 per sector is very few; read them as even more optimistic than the `vida` set, as direction only. Label-to-email consistency was checked before measuring (five email texts were corrected for that reason); nothing was changed after measuring.

## Features

**Catalog**
- CSV upload from the panel: validation report first, then confirmation, one-click undo.
- Single-record editing, bulk price/stock editing, CSV export, an "updating" mode.
- Scheduled CSV, REST, SQLite and webhook connectors.

**Company information**
- You write the answers to ready-made questions ("What do you do, where are you, what are your hours?") once in the panel, and can add your own questions.
- When a customer asks, your text is sent verbatim. The model only picks which question was asked; a question with no written answer is never shown to the model and the email goes to a human.

**Panel (Next.js)**
- Today, requests, outgoing mail, customers, catalog, stock-software connection, customer-specific prices.
- Statistics, weekly summary (PDF/Excel download), cost, AI service, settings, privacy, activity history.
- Request locking and assignment.

**Users and roles**
- Multi-user. Administrator and Operator are built in; an administrator can name their own roles and grant "view/edit" per area. Permissions are enforced in the API.
- Sign in with email or username and password; password reset by a code sent by email.

**Mail, privacy, security**
- IMAP/SMTP (TLS only), OAuth for Gmail and Microsoft 365.
- Personal-data masking, retention period, deleting a sender's data.
- Security notes: [SECURITY.md](SECURITY.md).

## What you should know (limits)

- **Automatic sending is on by default.** Replies that pass the rules go out by themselves (after a 3-minute delay, cancellable from the panel). Turn it off with `POSTA_OTOMATIK_GONDERIM=0`. Try it on your own address first.
- **Text sent to the model goes to an external provider (Anthropic/OpenAI/Gemini).** Personal data such as names, emails, phone numbers, national ID and IBAN is masked first; masking is rule-based and cannot catch every name or address in free text. If masking cannot be verified, the email is not sent to the model. **This is not a KVKK/GDPR compliance guarantee**; the business is the data controller, so take legal advice of your own.
- Measurements use **synthetic** data; on a small set (126 emails) they show direction, not certainty. Understanding accuracy on the test set is lower than on the dev set.
- Attachment reading is limited: Excel/CSV and text-layer PDF are read by rules (no model); for scanned pages and images, local OCR is tried if Tesseract is installed (only orders written with catalog codes). **OCR is not reliable and the measurement is limited:** it was tried on phone photos of 10 pages shown on a computer screen (62 items; no paper printouts or real scans). With the screen's interface lines left in the photo, all 10 were handed to a human; with the interface cropped out, 2 were read correctly, 7 were handed over, and 1 had a wrong quantity (a 5/2 confusion such as "50" read as "20", with a confidence score above the threshold). On 20 clean digital pages the same confusion appeared in 3. So the confidence threshold does not catch this error; every item read from an attachment already becomes a draft that needs human approval for this reason. If even one line is uncertain the attachment is not read, the email goes to a human, and the customer gets an "we received your attachment" reply. Items read from an attachment are never sent automatically; they become a draft. Optional package: `pip install ".[ek]"`.
- The mailbox connection (IMAP/SMTP) was tested **at protocol level**: real sockets and TLS, against an independent IMAP server (pymap) and an SMTP server, 12 checks passed (login, the "only take mail from these senders" filter and its OR search, the date filter, marking as read, sending replies and headers, wrong password, untrusted certificate). Repeat with `python scripts/protokol_testi.py <python_path>`. On a real provider it was tried by hand with a single Gmail account and a 16-character app password (2026-12-25): the test emails we sent ourselves were received and one order question got an automatic reply about 4 minutes later. That was one account and a few emails, and no rates were recorded. **Microsoft 365, Dovecot and Gmail via OAuth were not tried with a real account**; STARTTLS is not in this test.
- The login attempt limit is tied to the client address; `X-Forwarded-For` behind a reverse proxy is not supported yet.
- Multi-word dictionary phrases (e.g. "stainless steel") must be defined separately in the profile; misspelled forms are not guessed automatically.
- Data sent to the provider and its cost are charged to your account; set a daily budget cap with `POSTA_GUNLUK_BUTCE`.

## Permission and custom development

Installation, the user guide and the documents are not in this repository; they are shared separately on request. Running or using the software, adapting it to your business (custom development), installation support or any other permission requires written permission: **ferhatkoc154@gmail.com**

## Contributing and license

[ROADMAP.md](ROADMAP.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · License: source-available, all rights reserved ([LICENSE](LICENSE)). The code can be read and inspected; **running, copying, modifying, integrating and distributing it require written permission** (granted by the copyright holder; the address is in the LICENSE file). It is not open source.
