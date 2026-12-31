-- Synthetic rows in the exact schema produced by the startup of b842700c0a1caf3a35b315ac8c158c4f3f3dc72a. No production data.
BEGIN TRANSACTION;
CREATE TABLE antiscam_profile (bot_id INTEGER PRIMARY KEY, avatar_digest TEXT NOT NULL);
INSERT INTO "antiscam_profile" VALUES(777,'synthetic-avatar-digest');
CREATE TABLE campaign_subscribers (user_id INTEGER PRIMARY KEY, opted_in INTEGER NOT NULL CHECK(opted_in IN (0,1)));
INSERT INTO "campaign_subscribers" VALUES(101,1);
INSERT INTO "campaign_subscribers" VALUES(102,0);
CREATE TABLE checks (id INTEGER PRIMARY KEY, user_id INTEGER, target TEXT, verdict TEXT, created REAL);
INSERT INTO "checks" VALUES(1,101,'example.test','warning',1700000000.0);
CREATE TABLE delegated_admins (user_id INTEGER PRIMARY KEY, granted_by INTEGER NOT NULL, granted_at REAL NOT NULL, username_at_grant TEXT, generation TEXT NOT NULL);
INSERT INTO "delegated_admins" VALUES(102,99,1700000000.0,'synthetic_delegate','synthetic-generation');
CREATE TABLE payments (charge_id TEXT PRIMARY KEY, user_id INTEGER, stars INTEGER, created REAL, refunded INTEGER NOT NULL DEFAULT 0, kind TEXT NOT NULL DEFAULT 'legacy', invoice_payload TEXT, first_recurring INTEGER, legacy_expires REAL, canceled INTEGER NOT NULL DEFAULT 0, credit_start REAL, credit_end REAL);
INSERT INTO "payments" VALUES('synthetic-prepaid',101,297,1700000002.0,0,'prepaid','synthetic-paid-quote',NULL,NULL,0,1700000002.0,4102444800.0);
INSERT INTO "payments" VALUES('synthetic-legacy',101,99,1700000000.0,0,'legacy',NULL,1,4102444800.0,0,NULL,NULL);
INSERT INTO "payments" VALUES('synthetic-refunded',102,99,1700000000.0,1,'legacy',NULL,1,1700000001.0,1,NULL,NULL);
CREATE TABLE premium_invoices (payload TEXT PRIMARY KEY, user_id INTEGER NOT NULL, months INTEGER NOT NULL, stars INTEGER NOT NULL, created REAL NOT NULL, tracked INTEGER NOT NULL DEFAULT 0, checkout_at REAL);
INSERT INTO "premium_invoices" VALUES('synthetic-paid-quote',101,3,297,1700000000.0,1,1700000001.0);
INSERT INTO "premium_invoices" VALUES('synthetic-pending-quote',102,1,99,1700000000.0,1,1700000001.0);
CREATE TABLE premium_legacy_approvals (user_id INTEGER NOT NULL, stars INTEGER NOT NULL, PRIMARY KEY (user_id, stars));
INSERT INTO "premium_legacy_approvals" VALUES(101,99);
CREATE TABLE premium_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL UNIQUE,
            rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
            body TEXT NOT NULL CHECK (length(body) <= 300),
            text_state TEXT NOT NULL CHECK (text_state IN ('none','pending','visible','hidden')),
            revision TEXT NOT NULL, updated_at REAL NOT NULL);
INSERT INTO "premium_reviews" VALUES(1,101,5,'Synthetic review','visible','synthetic-review-revision',1700000001.0);
CREATE TABLE premium_unverified_payments (charge_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, currency TEXT NOT NULL, stars INTEGER NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL);
INSERT INTO "premium_unverified_payments" VALUES('synthetic-unverified',102,'XTR',99,'synthetic-pending-quote',1700000002.0);
CREATE TABLE referral_edges (invitee_id INTEGER PRIMARY KEY, inviter_id INTEGER NOT NULL, captured_at REAL NOT NULL, confirmed_at REAL);
INSERT INTO "referral_edges" VALUES(102,101,1700000000.0,1700000001.0);
INSERT INTO "referral_edges" VALUES(103,101,1700000000.0,NULL);
CREATE TABLE referral_milestones (inviter_id INTEGER NOT NULL, milestone INTEGER NOT NULL, awarded_at REAL, awarded_until REAL, PRIMARY KEY (inviter_id, milestone));
INSERT INTO "referral_milestones" VALUES(101,1,1700000001.0,4102444800.0);
CREATE TABLE support_replies (id INTEGER PRIMARY KEY AUTOINCREMENT, nonce TEXT UNIQUE NOT NULL, ticket_id INTEGER NOT NULL, body TEXT NOT NULL, created REAL NOT NULL);
INSERT INTO "support_replies" VALUES(1,'synthetic-reply',1,'Synthetic reply',1700000001.0);
CREATE TABLE support_tickets (id INTEGER PRIMARY KEY AUTOINCREMENT, nonce TEXT UNIQUE NOT NULL, user_id INTEGER NOT NULL, lang TEXT NOT NULL, body TEXT NOT NULL, created REAL NOT NULL, status TEXT NOT NULL DEFAULT 'open', closed_at REAL);
INSERT INTO "support_tickets" VALUES(1,'synthetic-ticket',101,'ru','Synthetic support body',1700000000.0,'open',NULL);
INSERT INTO "support_tickets" VALUES(2,'synthetic-closed-ticket',102,'en','Another synthetic request',1700000000.0,'closed',1700000002.0);
CREATE TABLE usage (user_id INTEGER, day TEXT, n INTEGER, PRIMARY KEY (user_id, day));
INSERT INTO "usage" VALUES(101,'2026-12-30',17);
CREATE TABLE user_identities (user_id INTEGER PRIMARY KEY, username TEXT UNIQUE);
INSERT INTO "user_identities" VALUES(101,'synthetic_user');
INSERT INTO "user_identities" VALUES(102,'synthetic_delegate');
CREATE TABLE users (id INTEGER PRIMARY KEY, verified INTEGER NOT NULL DEFAULT 0, lang TEXT, alert_mode TEXT, premium_until REAL, ref_count INTEGER);
INSERT INTO "users" VALUES(101,1,'ru','me',4102444800.0,9);
INSERT INTO "users" VALUES(102,1,'en','chat',0.0,0);
INSERT INTO "users" VALUES(103,0,'uk',NULL,0.0,0);
CREATE INDEX checks_user ON checks (user_id, id);
CREATE INDEX usage_day ON usage (day);
CREATE INDEX referral_inviter ON referral_edges (inviter_id, confirmed_at);
CREATE INDEX payments_user_kind ON payments (user_id, kind);
CREATE INDEX payments_invoice ON payments (invoice_payload);
CREATE INDEX premium_quote_retention ON premium_invoices (tracked, checkout_at, created);
CREATE INDEX unverified_quote ON premium_unverified_payments (payload);
CREATE INDEX support_user_created ON support_tickets (user_id, created);
CREATE INDEX support_status_id ON support_tickets (status, id);
CREATE INDEX support_replies_ticket ON support_replies (ticket_id, id);
CREATE INDEX premium_reviews_order ON premium_reviews(updated_at DESC,id DESC);
CREATE INDEX premium_reviews_state ON premium_reviews(text_state,updated_at,id);
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('support_tickets',2);
INSERT INTO "sqlite_sequence" VALUES('support_replies',1);
INSERT INTO "sqlite_sequence" VALUES('premium_reviews',1);
COMMIT;
