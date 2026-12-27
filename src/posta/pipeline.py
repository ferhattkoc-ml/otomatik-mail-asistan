"""Uçtan uca hat: tek bir maili baştan sona işler.

Sıra (her adım bir önceki geçmeden çalışmaz):
 1 ön eleme -> 2 gönderen hız sınırı -> 3 ek/özel tür -> 4 temizlik -> 5 görüşme kapısı
 (insan devraldı mı, sınır aşıldı mı) -> 6 gönderen doğrulama -> 7 maskeleme -> 8 anlama
 (tek model çağrısı) -> 9 katalog sorgusu -> 10 şablonlu cevap -> 11 cila + doğrulama ->
 12 görüşme/talep güncelleme -> 13 otomatik gönderim kararı -> giden kutusu.

Güvenlik ilkesi: emin olunmayan her yerde cevap UYDURULMAZ; sabit "ekibimize iletildi"
cevabı gider ve görüşme panele düşer. Model çağrısı yalnız maskelemeyi geçen metinle yapılır.
Sağlayıcı hataları yakalanmaz: `Runner` onları `policy.classify_failure` ile sınıflar.
Bu modül dış dünyaya (mail sunucusu) dokunmaz; yalnız giden kutusuna yazar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from .attachments import ReadResult, read_attachments
from .code_match import read_codes
from .catalog_source import CatalogSource
from .customer_prices import resolve as resolve_price
from .order_confirm import is_order_confirmation
from .cleaning import clean_email
from .company_info import InfoTopic
from .compose import (
    contact_request_line,
    Reply, ReplyMode, ReplySettings, _empty_facts, compose_ack, compose_handoff, compose_reply, info_blocks, usable_name,
)
from .content_kind import ContentKind, classify_content
from .conversation import ContactInfo, ConversationSettings, Stage, advance, extract_contact, missing_contact_fields
from .handoff import Action, Limits, gate, mark_handed_off
from .limits import RateLimiter
from .mail_io import OutgoingMail, build_outgoing
from .masking import prepare_for_model
from .model_client import ModelClient
from .models import Email
from .ocr import default_engine
from .outbox import Outbox
from .polish import DEFAULT_TONE, polish
from .policy import AutoSendSettings, SendAction, SendDecision, decide_send
from .prefilter import prefilter
from .profile import Profile
from .query import ItemStatus, query_items
from .request import Request, RequestStatus, build_request
from .sender_auth import verify_sender
from .store import SqliteConversationStore, SqliteRequestStore
from .templates import Templates
from .understanding import Intent, Understanding, understand
from .understanding import Item as UItem


class Result(str, Enum):
    SKIPPED = "skipped"        # ön eleme: otomatik/boş/kendi maili (cevap yok)
    RATE_LIMITED = "rate_limited"  # hız sınırı: asistan sustu
    SILENT = "silent"          # insan devraldı / görüşme devirde: yalnız panele düşer
    AUTO = "auto"              # cevap giden kutusuna gecikmeli otomatik olarak yazıldı
    DRAFT = "draft"            # cevap taslak olarak panele bırakıldı


@dataclass
class Outcome:
    result: Result
    reasons: list[str] = field(default_factory=list)
    intent: Intent | None = None
    outbox_id: int | None = None
    reply_text: str = ""
    handoff: bool = False          # görüşme ayrıca insana (panele) düşüyor
    polished: bool = False
    codes: list[str] = field(default_factory=list)  # cevapta sözü geçen ürün kodları (müşteri hafızası için)
    stage: Stage | None = None
    request: Request | None = None


@dataclass
class PipelineConfig:
    domain: str                                   # giden Message-ID alan adı
    own_addresses: tuple[str, ...] = ()
    trusted_auth_servers: tuple[str, ...] = ()
    reply: ReplySettings = field(default_factory=lambda: ReplySettings("Firmamız"))
    send: AutoSendSettings = field(default_factory=AutoSendSettings)
    conversation: ConversationSettings = field(default_factory=ConversationSettings)
    limits: Limits = field(default_factory=Limits)
    masking: bool = True        # varsayılan açık; kapatılırsa model ham metni görür
    polish: bool = True         # üslup cilası (doğrulamalı), varsayılan açık
    tone: str = DEFAULT_TONE
    info: dict[str, InfoTopic] = field(default_factory=dict)  # cevabı yazılmış firma bilgisi soruları


class Pipeline:
    def __init__(
        self,
        profile: Profile,
        templates: Templates,
        catalog: CatalogSource,
        model: ModelClient,
        *,
        conversations: SqliteConversationStore,
        requests: SqliteRequestStore,
        outbox: Outbox,
        limiter: RateLimiter,
        config: PipelineConfig,
        ocr=None,
        prices=None,
    ) -> None:
        self.profile, self.templates, self.catalog, self.model = profile, templates, catalog, model
        self.conversations, self.requests, self.outbox, self.limiter = conversations, requests, outbox, limiter
        self.cfg = config
        self.prices = prices  # CustomerPrices ya da None (özel fiyat yok)
        self.ocr = ocr  # None: Tesseract varsa kullanılır (ilk kullanımda aranır)
        self._ocr_looked = ocr is not None

    # ------------------------------------------------------------------

    def process(self, email: Email, now: datetime, *, waited_seconds: int = 0, mail_id: int | None = None) -> Outcome:
        cfg = self.cfg
        today = now.date() if isinstance(now, datetime) else now

        decision = prefilter(email, cfg.own_addresses)
        if decision.skip:
            return Outcome(Result.SKIPPED, [f"ön eleme: {decision.reason.value if decision.reason else ''}"])

        if not self.limiter.check_incoming(email.sender, now).allowed:
            return Outcome(Result.RATE_LIMITED, ["gönderen/alan adı hız sınırı aşıldı"])

        content = classify_content(email)
        cleaned = clean_email(email)
        conv = self.conversations.get_or_create(email)
        contact = extract_contact(email, cleaned)

        g = gate(conv, limits=cfg.limits, settings=cfg.conversation, incoming_contact=contact)
        if g.action is Action.SILENT:
            advance(conv, email, None, settings=cfg.conversation, contact=contact, replied=False, has_items=False)
            self.conversations.save(conv, now)
            return Outcome(Result.SILENT, [g.reason], stage=conv.stage, handoff=True)

        name = usable_name(email.sender_name) or (conv.contact.name or None)

        # --- teklife verilen onay: kart "sipariş onaylandı" olur, cevap taslak olarak insana düşer (model çağrılmaz) ---
        if not content.kinds and is_order_confirmation(cleaned.body):
            card = self.requests.get(conv.key)
            if card is not None and str(card["status"]) == RequestStatus.QUOTED.value:
                self.requests.set_status(conv.key, RequestStatus.ORDERED, now)
                reply = Reply(self.templates.render("siparis_alindi"), ReplyMode.HANDOFF, ["müşteri teklifi onayladı"], _empty_facts())
                mark_handed_off(conv, "müşteri teklifi onayladı")
                reasons = ["müşteri teklifi onayladı: sipariş insan tarafından teyit edilmeli"]
                if not verify_sender(email, cfg.trusted_auth_servers).auto_send_allowed:
                    reasons.append("gönderen doğrulanamadı")
                return self._finish_static(email, conv, contact, reply, now, waited_seconds, mail_id, intent=None, force_draft=reasons)

        # --- sabit (modelsiz) cevaplar: sınır aşımı, ek/özel tür -----------------
        if g.action is Action.HANDOFF_REPLY:
            reply = compose_handoff(self.profile, self.templates, cfg.reply, name, g.reason)
            mark_handed_off(conv, g.reason)
            return self._finish_static(email, conv, contact, reply, now, waited_seconds, mail_id, intent=None)
        from_attachment: ReadResult | None = None
        attachment_note: list[str] = []
        if content.handoff:
            read = self._read_attachment_items(email, content)
            if read is not None and read.ok:
                from_attachment = read
            else:
                reply = (compose_ack(self.templates, cfg.reply, name) if content.ack_reply
                         else compose_handoff(self.profile, self.templates, cfg.reply, name, "ek veya özel tür"))
                if read is not None and read.reasons:  # okunamayan ekin nedeni yalnız taslaktaki nedenler listesine gider
                    reply = Reply(reply.text, reply.mode, reply.reasons + [f"ek okunamadı: {r}" for r in read.reasons[:3]], reply.facts)
                return self._finish_static(email, conv, contact, reply, now, waited_seconds, mail_id, intent=None)

        auth = verify_sender(email, cfg.trusted_auth_servers)
        # Müşteriye özel fiyat YALNIZ gönderen doğrulandıysa (SPF/DKIM/DMARC) uygulanır; yoksa herkes gibi liste fiyatı gider.
        special = self.prices.match(email.sender) if self.prices is not None and auth.auto_send_allowed else None
        price_for = (lambda item: resolve_price(special, item)) if special else None

        # Mail çok uzunsa (temizlik sonrası üst sınır aşıldı) kuyruğu görmeden cevaplamayız ve modele
        # göndermeyiz: hem maliyet tavanı hem "emin değilsek uydurmuyoruz" ilkesi.
        if cleaned.truncated:
            reply = compose_handoff(self.profile, self.templates, cfg.reply, name, "mail çok uzun")
            return self._finish_static(email, conv, contact, reply, now, waited_seconds, mail_id, intent=None,
                                       sender_ok=auth.auto_send_allowed)

        code_note: list[str] = []
        if from_attachment is not None:  # ek tablosundan kuralla okunan kalemler: model çağrılmaz, metin dışarı çıkmaz
            u = Understanding(Intent.QUANTITY_OR_QUOTE, [UItem(dict(f), True) for f in from_attachment.items])
            attachment_note = ["ekten okunan kalemler: onayınız gerekir"]
            if cleaned.body.strip():
                attachment_note.append("mail metni ek okumada kullanılmadı; metni de kontrol edin")
        elif (code_read := read_codes(self.profile, self.catalog, email.subject, cleaned.body)) is not None:
            # Müşteri katalog kodunu yazmış: ürün katalogdan birebir bulunur, model çağrılmaz (veri dışarı çıkmaz).
            intent = (Intent.QUANTITY_OR_QUOTE if code_read.quote
                      else Intent.PRICE if code_read.asked_price else Intent.STOCK_OR_SPEC)
            u = Understanding(intent, [UItem(dict(f), code_read.asked_price) for f in code_read.items])
            attachment_note = code_read.notes if code_read.force_draft else []
            code_note = code_read.notes[:1]
        else:
            # --- maskeleme ve anlama -------------------------------------------------
            names = [n for n in (email.sender_name, conv.contact.name, contact.name) if n]
            if cfg.masking:
                prepared = prepare_for_model(cleaned.body, names=names)
                if not prepared.ok:
                    reply = compose_handoff(self.profile, self.templates, cfg.reply, name,
                                            f"kişisel veri maskelenemedi ({prepared.reason})")
                    return self._finish_static(email, conv, contact, reply, now, waited_seconds, mail_id, intent=None,
                                               sender_ok=auth.auto_send_allowed)
                model_text = prepared.text
            else:
                model_text = cleaned.body

            info_questions = {tid: t.question for tid, t in cfg.info.items()}
            understood = understand(self.model, self.profile, model_text, topics=info_questions or None)
            if not understood.ok or understood.understanding is None:
                reply = compose_handoff(self.profile, self.templates, cfg.reply, name,
                                        f"mail anlaşılamadı ({understood.reason})")
                return self._finish_static(email, conv, contact, reply, now, waited_seconds, mail_id, intent=None,
                                           sender_ok=auth.auto_send_allowed)
            u = understood.understanding

        # --- sorgu ve cevap ------------------------------------------------------
        contact_missing: list[str] = []
        info = info_blocks([(cfg.info[t].question, cfg.info[t].answer) for t in u.topics if t in cfg.info])
        if u.intent is Intent.COMPLAINT:
            reply = compose_handoff(self.profile, self.templates, cfg.reply, name, "şikayet: insan ilgilenmeli")
            query = None
        elif u.intent is Intent.GENERAL_INFO and not u.items and not info:
            # Genel soru ama bu konuda yazılmış cevap yok: ürün cümlesi ("iletişim bilgilerinizi paylaşın") yersiz kalır.
            reply = compose_handoff(self.profile, self.templates, cfg.reply, name, "genel soru: hazır cevap yok")
            query = None
        else:
            query = query_items(self.profile, self.catalog, u.raw_items())
            if conv.quote_intent or u.intent is Intent.QUANTITY_OR_QUOTE:
                merged = ContactInfo(**vars(conv.contact))
                merged.merge(contact)
                contact_missing = [m for m in missing_contact_fields(merged, cfg.conversation) if m != "email"]
            reply = compose_reply(self.profile, self.templates, self.catalog, query, settings=cfg.reply,
                                  today=today, customer_name=name, asked_price=u.asked_price(),
                                  contact_missing=contact_missing, info_blocks=info, price_for=price_for)

        polished = False
        if cfg.polish and reply.facts["codes"] + reply.facts["prices"] + reply.facts["quantities"]:
            protected = [self.templates.render("uzmana_yonlendir"), cfg.reply.company_name, *info]
            ask = contact_request_line(self.templates, contact_missing)
            if ask:
                protected.append(ask)
            if cfg.reply.disclaimer:
                protected.append(self.templates.render("baglayici_degil"))
            result = polish(self.model, reply, protected=protected, tone=cfg.tone)
            if result.polished:
                reply = Reply(result.text, reply.mode, reply.reasons, reply.facts)
                polished = True

        # --- gönderim kararı, sonra görüşme/talep güncellemesi -------------------
        decision_ = self._decide(intent=u.intent, waited=waited_seconds, sender_ok=auth.auto_send_allowed,
                                 recipient=email.sender, now=now, static=u.intent is Intent.COMPLAINT,
                                 force_draft=attachment_note)
        has_items = bool(query and any(r.status is not ItemStatus.NEEDS_INFO for r in query.items))
        stage = advance(conv, email, u.intent, settings=cfg.conversation, contact=contact,
                        replied=decision_.action is SendAction.SEND, has_items=has_items)

        request = None
        if query is not None:
            stale = self.catalog.is_stale(today, self.profile.max_catalog_age_days)
            request = build_request(self.profile, conv, query, today=today, catalog_stale=stale, price_for=price_for,
                                    price_customer=special.id if special else None)
            if request is not None:
                self.requests.save(request, now)
        if not self.conversations.save_respecting_takeover(conv, now):  # ekip işlem sırasında devraldı
            return Outcome(Result.SILENT, ["görüşme işlem sırasında ekibe devredildi"], intent=u.intent, stage=stage, handoff=True,
                           request=request)

        outcome = self._enqueue(email, reply, decision_, now, mail_id, conv.key)
        outcome.intent, outcome.polished, outcome.stage, outcome.request = u.intent, polished, stage, request
        outcome.handoff = reply.mode is ReplyMode.HANDOFF
        outcome.codes = list(reply.facts.get("codes", []))
        outcome.reasons = decision_.reasons + [r for r in reply.reasons if r not in decision_.reasons] + code_note
        return outcome

    # ------------------------------------------------------------------

    def _read_attachment_items(self, email: Email, content) -> ReadResult | None:
        """Yalnız "tek başına ek" olan mailde (iletme, yalnız görsel, boş mail değil) ekten kalem okumayı dener."""
        if not content.kinds <= {ContentKind.ATTACHMENT, ContentKind.IMAGE_ONLY} or ContentKind.ATTACHMENT not in content.kinds:
            return None
        if not self._ocr_looked:
            self.ocr, self._ocr_looked = default_engine(), True
        return read_attachments(email, self.profile, self.catalog, self.ocr)

    def _decide(self, *, intent: Intent | None, waited: int, sender_ok: bool, recipient: str, now: datetime,
                static: bool = False, force_draft: list[str] | None = None):
        settings = self.cfg.send
        if force_draft:  # ekten okunan kalemler hiçbir zaman otomatik gitmez; otomatik gönderim kotası da harcanmaz
            first = decide_send(settings, intent=intent, waited_seconds=waited, sender_allowed=sender_ok, static_reply=static)
            return SendDecision(SendAction.DRAFT, 0, first.reasons + [r for r in force_draft if r not in first.reasons])
        first = decide_send(settings, intent=intent, waited_seconds=waited, sender_allowed=sender_ok,
                            static_reply=static)
        if first.action is SendAction.SEND and not self.limiter.try_reserve_auto_send(recipient, now).allowed:
            return decide_send(settings, intent=intent, waited_seconds=waited, sender_allowed=sender_ok,
                               daily_cap_ok=False, static_reply=static)
        return first

    def _finish_static(self, email: Email, conv, contact, reply: Reply, now: datetime, waited: int,
                       mail_id: int | None, *, intent: Intent | None, sender_ok: bool = True,
                       force_draft: list[str] | None = None) -> Outcome:
        decision_ = self._decide(intent=intent, waited=waited, sender_ok=sender_ok, recipient=email.sender,
                                 now=now, static=True, force_draft=force_draft)
        stage = advance(conv, email, intent, settings=self.cfg.conversation, contact=contact,
                        replied=decision_.action is SendAction.SEND, has_items=False)
        if not self.conversations.save_respecting_takeover(conv, now):
            return Outcome(Result.SILENT, ["görüşme işlem sırasında ekibe devredildi"], stage=stage, handoff=True)
        outcome = self._enqueue(email, reply, decision_, now, mail_id, conv.key)
        outcome.stage, outcome.handoff = stage, True
        outcome.reasons = decision_.reasons + [r for r in reply.reasons if r not in decision_.reasons]
        return outcome

    def _enqueue(self, email: Email, reply: Reply, decision_, now: datetime, mail_id: int | None,
                 conv_key: str) -> Outcome:
        mail: OutgoingMail = build_outgoing(email, reply.text, domain=self.cfg.domain, automatic=True)
        if decision_.action is SendAction.SEND:
            eid = self.outbox.add_auto(mail, now, decision_.delay_seconds, conv_key=conv_key, mail_id=mail_id)
            return Outcome(Result.AUTO, outbox_id=eid, reply_text=reply.text)
        eid = self.outbox.add_draft(mail, now, decision_.reasons, conv_key=conv_key, mail_id=mail_id)
        return Outcome(Result.DRAFT, outbox_id=eid, reply_text=reply.text)
