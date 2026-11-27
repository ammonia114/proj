CREATE TABLE chat_update_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, message_id INTEGER NOT NULL REFERENCES chat_messages(id)
);
INSERT INTO chat_update_log(seq,message_id) SELECT seq,message_id FROM chat_updates;
DROP TABLE chat_updates;
