<div align="center">

# Posta Asistan

**A customer email arrives. The reply is ready, with real price and stock from your own catalog.**<br>
It does not make things up; when unsure, it hands the email to a human.

[![ci](https://github.com/ferhattkoc-ml/otomatik-mail-asistan/actions/workflows/ci.yml/badge.svg)](https://github.com/ferhattkoc-ml/otomatik-mail-asistan/actions/workflows/ci.yml)

[Türkçe](README.md) · **English**

[Example](#example) · [How it works](#how-it-works) · [Sectors](#ready-made-sectors) · [Features](#features) · [Limits](#what-you-should-know-limits) · [Permission](#permission-and-custom-development)

</div>

A **catalog-backed email reply assistant** for small businesses. It reads an incoming email, works out what is being asked, finds the price and stock in **your own catalog**, writes a templated reply and sends it. If information is missing it asks the customer a question; if it does not know something it does not invent an answer and says "our specialists will contact you".

> Status: 0.1, first release. **The assistant itself works in Turkish only** (emails, replies and the panel are in Turkish). Not tried in production with a real mailbox; all measurements use synthetic data.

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

The product code and stock come from the catalog. If a product is not in the catalog, no answer is invented; the customer is told a specialist will follow up, or the email goes to a human.

## Panel

The screenshots use demo data (sample catalog and synthetic customers). The panel is in Turkish.

![Today: summary of pending work](docs/panel-bugun.png)
![Customer request: prices prepared by the assistant, status and owner](docs/panel-talep.png)
![Catalog: the single source of price and stock information](docs/panel-katalog.png)

## How it works

The model does not decide what the reply says. It only **understands** the email (one call: intent, items, values); everything else is rule-based:

```
pre-filter → rate limit → personal-data masking → understanding (model) → normalization
           → catalog lookup → templated reply → validation → send decision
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

Each sector has 8-9 sample emails and recorded model responses. Products and prices in the sample catalogs are made up. Understanding accuracy was **measured only for the `vida` profile**; the other sectors have no measurement, and their demo responses were recorded once on synthetic emails.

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
- Measurements use **synthetic** data; on a small set (48 emails) they show direction, not certainty. Understanding accuracy on the test set is lower than on the dev set.
- Attachment reading is limited: Excel/CSV and text-layer PDF are read by rules (no model); for scanned pages and images, local OCR is tried if Tesseract is installed (only orders written with catalog codes; not tried on real scans or phone photos). If even one line is uncertain the attachment is not read, the email goes to a human, and the customer gets an "we received your attachment" reply. Items read from an attachment are never sent automatically; they become a draft. Optional package: `pip install ".[ek]"`.
- The login attempt limit is tied to the client address; `X-Forwarded-For` behind a reverse proxy is not supported yet.
- Multi-word dictionary phrases (e.g. "stainless steel") must be defined separately in the profile; misspelled forms are not guessed automatically.
- Data sent to the provider and its cost are charged to your account; set a daily budget cap with `POSTA_GUNLUK_BUTCE`.

## Permission and custom development

Installation, the user guide and the documents are not in this repository; they are shared separately on request. Running or using the software, adapting it to your business (custom development), installation support or any other permission requires written permission: **ferhatkoc154@gmail.com**

## Contributing and license

[ROADMAP.md](ROADMAP.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · License: source-available, all rights reserved ([LICENSE](LICENSE)). The code can be read and inspected; **running, copying, modifying, integrating and distributing it require written permission** (granted by the copyright holder; the address is in the LICENSE file). It is not open source.
