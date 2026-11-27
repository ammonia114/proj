CREATE TABLE users (
    number INTEGER PRIMARY KEY CHECK(number BETWEEN 1000 AND 9999),
    email TEXT UNIQUE, recovery_hash TEXT UNIQUE,
    credit INTEGER NOT NULL DEFAULT 60 CHECK(credit BETWEEN 0 AND 100),
    created_at INTEGER NOT NULL
);
CREATE TABLE user_devices (
    id TEXT PRIMARY KEY CHECK(length(id)=16),
    user_id INTEGER NOT NULL REFERENCES users(number),
    token_hash TEXT NOT NULL UNIQUE, created_at INTEGER NOT NULL
);
CREATE INDEX device_user ON user_devices(user_id);
CREATE TABLE email_challenges (
    id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL,
    purpose TEXT NOT NULL CHECK(purpose IN ('bind','login')),
    user_id INTEGER REFERENCES users(number), binding TEXT NOT NULL,
    code_hash TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, consumed_at INTEGER
);
CREATE INDEX challenges_binding ON email_challenges(email,purpose,binding,id DESC);
CREATE TABLE rate_events (bucket TEXT NOT NULL, at INTEGER NOT NULL);
CREATE INDEX rate_bucket ON rate_events(bucket,at);
CREATE INDEX rate_at ON rate_events(at);

CREATE TABLE campus_areas (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, aliases TEXT NOT NULL DEFAULT '',
    building TEXT NOT NULL DEFAULT '', floor TEXT NOT NULL DEFAULT '',
    handoff INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1,
    longitude REAL, latitude REAL, region TEXT NOT NULL DEFAULT ''
);
CREATE TABLE campus_maps (
    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL CHECK(kind IN ('plan','model')),
    title TEXT NOT NULL, building TEXT NOT NULL DEFAULT '', floor TEXT NOT NULL DEFAULT '',
    filename TEXT NOT NULL UNIQUE, active INTEGER NOT NULL DEFAULT 0,
    camera TEXT NOT NULL DEFAULT '{}', created_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX one_active_model ON campus_maps(kind) WHERE kind='model' AND active=1;
CREATE TABLE map_points (
    map_id INTEGER NOT NULL REFERENCES campus_maps(id) ON DELETE CASCADE,
    area_id TEXT NOT NULL REFERENCES campus_areas(id),
    x REAL, y REAL, z REAL, node TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (map_id,area_id)
);

CREATE TABLE found_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(number),
    tag TEXT NOT NULL, features TEXT NOT NULL, date_start TEXT, date_end TEXT,
    time_text TEXT NOT NULL DEFAULT '', area_id TEXT REFERENCES campus_areas(id),
    place TEXT NOT NULL DEFAULT '', image TEXT, image_expires INTEGER,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','review','handoff','returned')),
    visibility TEXT NOT NULL DEFAULT 'visible' CHECK(visibility IN ('visible','withdrawn','hidden')),
    created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, expires_at INTEGER NOT NULL
);
CREATE TABLE lost_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(number),
    tag TEXT NOT NULL, features TEXT NOT NULL, date_start TEXT, date_end TEXT,
    time_text TEXT NOT NULL DEFAULT '', area_id TEXT REFERENCES campus_areas(id),
    place TEXT NOT NULL DEFAULT '', image TEXT, image_expires INTEGER,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','recovered')),
    visibility TEXT NOT NULL DEFAULT 'visible' CHECK(visibility IN ('visible','withdrawn','hidden')),
    created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, expires_at INTEGER NOT NULL
);
CREATE INDEX found_tag_page ON found_items(tag,visibility,status,created_at DESC,id DESC);
CREATE INDEX lost_tag_page ON lost_items(tag,visibility,status,created_at DESC,id DESC);
CREATE INDEX found_public ON found_items(visibility,status,expires_at,created_at);
CREATE INDEX lost_public ON lost_items(visibility,status,expires_at,created_at);
CREATE INDEX found_area ON found_items(area_id,created_at);
CREATE INDEX lost_area ON lost_items(area_id,created_at);
CREATE INDEX found_owner ON found_items(user_id,created_at);
CREATE INDEX lost_owner ON lost_items(user_id,created_at);

CREATE TABLE favorites (
    user_id INTEGER NOT NULL REFERENCES users(number), kind TEXT NOT NULL CHECK(kind IN ('found','lost')),
    item_id INTEGER NOT NULL, created_at INTEGER NOT NULL, PRIMARY KEY(user_id,kind,item_id)
);
CREATE INDEX favorites_item ON favorites(kind,item_id);
CREATE TABLE claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT, item_id INTEGER NOT NULL REFERENCES found_items(id) ON DELETE CASCADE,
    claimant INTEGER NOT NULL REFERENCES users(number), evidence TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','rejected','withdrawn','approved','complete')),
    area_id TEXT REFERENCES campus_areas(id), place TEXT NOT NULL DEFAULT '', handoff_at TEXT NOT NULL DEFAULT '',
    proposed_by INTEGER REFERENCES users(number), plan_confirmed INTEGER NOT NULL DEFAULT 0,
    owner_confirmed INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX claim_one_pending ON claims(item_id,claimant) WHERE status IN ('pending','approved','complete');
CREATE UNIQUE INDEX claim_one_accepted ON claims(item_id) WHERE status IN ('approved','complete');
CREATE TABLE credit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(number),
    delta INTEGER NOT NULL, reason TEXT NOT NULL, event_key TEXT NOT NULL,
    created_at INTEGER NOT NULL, UNIQUE(user_id,event_key)
);
CREATE TABLE handoff_rewards (
    claim_id INTEGER PRIMARY KEY, first_user INTEGER NOT NULL, second_user INTEGER NOT NULL, awarded_at INTEGER NOT NULL
);
CREATE INDEX handoff_pair ON handoff_rewards(first_user,second_user,awarded_at);

CREATE TABLE chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, sender INTEGER NOT NULL REFERENCES users(number),
    body TEXT NOT NULL, mention INTEGER REFERENCES users(number), reply_id INTEGER REFERENCES chat_messages(id),
    ref_kind TEXT CHECK(ref_kind IN ('found','lost')), ref_id INTEGER,
    status TEXT NOT NULL CHECK(status IN ('public','pending','hidden')),
    created_at INTEGER NOT NULL, published_at INTEGER, read_at INTEGER
);
CREATE INDEX chat_public ON chat_messages(status,id);
CREATE INDEX chat_mentions ON chat_messages(mention,status,read_at,id);
CREATE TABLE chat_updates (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, message_id INTEGER NOT NULL UNIQUE REFERENCES chat_messages(id)
);
CREATE TABLE private_conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, first_user INTEGER NOT NULL REFERENCES users(number),
    second_user INTEGER NOT NULL REFERENCES users(number), first_read INTEGER NOT NULL DEFAULT 0,
    second_read INTEGER NOT NULL DEFAULT 0, last_id INTEGER NOT NULL DEFAULT 0,
    CHECK(first_user<second_user), UNIQUE(first_user,second_user)
);
CREATE INDEX conversation_first ON private_conversations(first_user,last_id DESC);
CREATE INDEX conversation_second ON private_conversations(second_user,last_id DESC);
CREATE TABLE private_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER NOT NULL REFERENCES private_conversations(id),
    sender INTEGER NOT NULL REFERENCES users(number), body TEXT NOT NULL,
    ref_kind TEXT CHECK(ref_kind IN ('found','lost')), ref_id INTEGER, created_at INTEGER NOT NULL
);
CREATE INDEX private_history ON private_messages(conversation_id,id);
CREATE TABLE private_blocks (
    blocker INTEGER NOT NULL REFERENCES users(number), blocked INTEGER NOT NULL REFERENCES users(number),
    created_at INTEGER NOT NULL, PRIMARY KEY(blocker,blocked)
);
CREATE TABLE reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT, reporter INTEGER NOT NULL REFERENCES users(number),
    kind TEXT NOT NULL CHECK(kind IN ('found','lost','chat','private')), target_id INTEGER NOT NULL,
    reason TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', created_at INTEGER NOT NULL,
    UNIQUE(reporter,kind,target_id)
);
CREATE TABLE moderation_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT, term TEXT NOT NULL UNIQUE,
    action TEXT NOT NULL CHECK(action IN ('block','review','exception'))
);
CREATE TABLE moderation_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL, target_type TEXT NOT NULL,
    target_id TEXT NOT NULL, reason TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE TABLE file_deletions (filename TEXT PRIMARY KEY);
INSERT INTO campus_areas(id,name,aliases,region,handoff) VALUES
 ('west-gate','西门','校区西门','西门',1),
 ('east-gate','东门','校区东门','东门',1),
 ('south-gate','南门','校区南门','南门',1),
 ('zhixing-avenue','知行大道','主干道','西门',0),
 ('zhengxin','正心楼','','西门',0),
 ('chuangzhi','创智楼','','',0),
 ('shaoxin','绍信学生公寓','绍信公寓,学生公寓','',0),
 ('shaoxin-4','绍信学生公寓4号楼','绍信4号楼,4号楼','',0),
 ('jingyue','竞越体育运动中心','竞越体育场,运动场,体育场,操场','',0);
