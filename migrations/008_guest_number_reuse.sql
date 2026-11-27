-- Earlier accounts have no complete record of deleted content or cleared profile fields.
ALTER TABLE users ADD COLUMN reclaimable_guest INTEGER NOT NULL DEFAULT 0 CHECK(reclaimable_guest IN (0,1));

CREATE TRIGGER keep_guest_after_account_change
AFTER UPDATE OF email,nickname,contact,credit,recovery_hash ON users
WHEN OLD.reclaimable_guest=1 AND (
    OLD.email IS NOT NEW.email OR OLD.nickname IS NOT NEW.nickname OR
    OLD.contact IS NOT NEW.contact OR OLD.credit IS NOT NEW.credit OR
    (OLD.recovery_hash IS NOT NULL AND OLD.recovery_hash IS NOT NEW.recovery_hash)
)
BEGIN
    UPDATE users SET reclaimable_guest=0 WHERE number=NEW.number;
END;

CREATE TRIGGER keep_guest_after_found_post AFTER INSERT ON found_items BEGIN
    UPDATE users SET reclaimable_guest=0 WHERE number=NEW.user_id AND reclaimable_guest=1;
END;
CREATE TRIGGER keep_guest_after_lost_post AFTER INSERT ON lost_items BEGIN
    UPDATE users SET reclaimable_guest=0 WHERE number=NEW.user_id AND reclaimable_guest=1;
END;
CREATE TRIGGER keep_guest_after_claim AFTER INSERT ON claims BEGIN
    UPDATE users SET reclaimable_guest=0 WHERE number IN (NEW.claimant,NEW.proposed_by) AND reclaimable_guest=1;
END;
CREATE TRIGGER keep_guest_after_proposal AFTER UPDATE OF proposed_by ON claims BEGIN
    UPDATE users SET reclaimable_guest=0 WHERE number=NEW.proposed_by AND reclaimable_guest=1;
END;
CREATE TRIGGER keep_guest_after_favorite AFTER INSERT ON favorites BEGIN
    UPDATE users SET reclaimable_guest=0 WHERE number=NEW.user_id AND reclaimable_guest=1;
END;
CREATE TRIGGER keep_guest_after_credit_event AFTER INSERT ON credit_events BEGIN
    UPDATE users SET reclaimable_guest=0 WHERE number=NEW.user_id AND reclaimable_guest=1;
END;
CREATE TRIGGER keep_guest_after_chat_message AFTER INSERT ON chat_messages BEGIN
    UPDATE users SET reclaimable_guest=0 WHERE number IN (NEW.sender,NEW.mention) AND reclaimable_guest=1;
END;
CREATE TRIGGER keep_guest_after_conversation AFTER INSERT ON private_conversations BEGIN
    UPDATE users SET reclaimable_guest=0 WHERE number IN (NEW.first_user,NEW.second_user) AND reclaimable_guest=1;
END;
CREATE TRIGGER keep_guest_after_private_message AFTER INSERT ON private_messages BEGIN
    UPDATE users SET reclaimable_guest=0 WHERE number=NEW.sender AND reclaimable_guest=1;
END;
CREATE TRIGGER keep_guest_after_block AFTER INSERT ON private_blocks BEGIN
    UPDATE users SET reclaimable_guest=0 WHERE number IN (NEW.blocker,NEW.blocked) AND reclaimable_guest=1;
END;
CREATE TRIGGER keep_guest_after_report AFTER INSERT ON reports BEGIN
    UPDATE users SET reclaimable_guest=0 WHERE number=NEW.reporter AND reclaimable_guest=1;
END;
CREATE TRIGGER keep_guest_after_handoff AFTER INSERT ON handoff_rewards BEGIN
    UPDATE users SET reclaimable_guest=0 WHERE number IN (NEW.first_user,NEW.second_user) AND reclaimable_guest=1;
END;
