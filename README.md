# Social Media Database

Three-tier social media web app using Flask, direct SQL, and SQLite.

**Team:** Jenil Kathrotia, Edwin Dominguez, Ethan Napo

## Features

Profiles, posts, comments, likes, friendships, mutual-friend suggestions, and direct messages.

## How it works

```mermaid
flowchart LR
    A[User] --> B[HTML / Jinja]
    B --> C[Flask Routes]
    C --> D[Validation and Logic]
    D --> E[sqlite3 + Direct SQL]
    E --> F[(SQLite Database)]
    F --> C
    C --> B

    classDef box fill:#f1efff,stroke:#8b79ff,color:#222;
    class A,B,C,D,E,F box;
```

## Database

`Users` · `Posts` · `Comments` · `Likes` · `Friendships` · `Messages`

![ER Diagram](Final_ER.jpg)

## BCNF
All six relations are in BCNF because every non-trivial functional dependency has a candidate key as its determinant:

Users:
userID → username, email, password, bio, joinDate

Posts:
postID → userID, content, postDate

Comments:
commentID → postID, userID, content, commentDate

Likes:
(postID, userID) → LikeDate

Friendships:
(userID1, userID2) → status, friendshipDate

Messages:
messageID → senderID, receiverID, messageContent, sentDate

## Run

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python create_db.py
python seed_db.py
flask --app app run --debug
```

Open: `http://127.0.0.1:5000`

Sample login:

```text
maya.chen@example.com
SamplePass123!
```

## Test

```bash
python test_posts.py
python test_features.py
```
