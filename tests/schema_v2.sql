CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL);
CREATE TABLE resumes (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), content TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, target_field TEXT NOT NULL DEFAULT '', feedback_request TEXT NOT NULL DEFAULT '');
CREATE TABLE comments (id INTEGER PRIMARY KEY, resume_id INTEGER NOT NULL REFERENCES resumes(id), author_id INTEGER NOT NULL REFERENCES users(id),
    content TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE comment_ratings (id INTEGER PRIMARY KEY, comment_id INTEGER NOT NULL REFERENCES comments(id), rater_id INTEGER NOT NULL REFERENCES users(id), helpful INTEGER NOT NULL, UNIQUE(comment_id,rater_id));
INSERT INTO users VALUES (1,'one@example.com','hash-one'),(2,'two@example.com','hash-two');
INSERT INTO resumes (id,user_id,content,target_field) VALUES (1,1,'<b>Literal old text</b>','SWE');
INSERT INTO comments (id,resume_id,author_id,content) VALUES (1,1,2,'Old feedback');
INSERT INTO comment_ratings VALUES (1,1,1,1);
PRAGMA user_version = 2;
