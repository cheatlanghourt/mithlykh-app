CREATE TABLE IF NOT EXISTS users (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username VARCHAR(32) NOT NULL UNIQUE,
    display_name VARCHAR(80) NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash CHAR(64) PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS sessions_expiry_idx ON sessions(expires_at);

ALTER TABLE users ADD COLUMN IF NOT EXISTS bio VARCHAR(200) NOT NULL DEFAULT '';
CREATE TABLE IF NOT EXISTS posts (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 content VARCHAR(3000) NOT NULL CHECK (length(btrim(content)) > 0),
 visibility VARCHAR(10) NOT NULL DEFAULT 'public' CHECK (visibility IN ('public','private')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS posts_author_idx ON posts(user_id,id DESC);
CREATE TABLE IF NOT EXISTS comments (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 post_id BIGINT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
 user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 content VARCHAR(500) NOT NULL CHECK (length(btrim(content)) > 0),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS comments_post_idx ON comments(post_id,id DESC);
CREATE TABLE IF NOT EXISTS reactions (
 post_id BIGINT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
 user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 emoji VARCHAR(40) NOT NULL,
 PRIMARY KEY(post_id,user_id)
);

-- v0.4.3: small private-development attachments, transactional with posts.
CREATE TABLE IF NOT EXISTS post_media (
 post_id BIGINT PRIMARY KEY REFERENCES posts(id) ON DELETE CASCADE,
 media_type VARCHAR(32) NOT NULL CHECK (media_type IN ('image/jpeg','image/png','image/webp','video/mp4','video/webm','audio/mpeg','audio/mp4','audio/ogg','audio/webm')),
 data BYTEA NOT NULL,
 byte_size INTEGER GENERATED ALWAYS AS (octet_length(data)) STORED,
 CHECK (octet_length(data) BETWEEN 1 AND 20971520),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- v0.5.0: independent follows and canonical friend pairs.
CREATE TABLE IF NOT EXISTS follows (
 follower_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 followed_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(follower_id, followed_id), CHECK(follower_id <> followed_id)
);
CREATE INDEX IF NOT EXISTS follows_reverse_idx ON follows(followed_id,follower_id);
CREATE TABLE IF NOT EXISTS friendships (
 low_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 high_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 requester_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','accepted')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(low_id,high_id), CHECK(low_id < high_id),
 CHECK(requester_id IN (low_id,high_id))
);
CREATE INDEX IF NOT EXISTS friendships_high_idx ON friendships(high_id,low_id);

-- v0.6.0: direct messages, durable history, friends-only access enforced by API.
CREATE TABLE IF NOT EXISTS direct_messages (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 sender_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 recipient_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 content VARCHAR(2000) NOT NULL CHECK (length(btrim(content)) > 0),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK(sender_id <> recipient_id)
);
CREATE INDEX IF NOT EXISTS direct_messages_pair_idx ON direct_messages
 ((LEAST(sender_id,recipient_id)),(GREATEST(sender_id,recipient_id)),id DESC);
