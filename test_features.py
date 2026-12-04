import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import seed_db
from app import app


ROOT = Path(__file__).parent


def reset_database(db_path):
    """Create and seed a fresh temporary database."""
    subprocess.run(
        [sys.executable, str(ROOT / "create_db.py")],
        cwd=db_path.parent,
        check=True,
    )

    conn = sqlite3.connect(db_path)

    try:
        seed_db.seed(conn)
    finally:
        conn.close()


def scalar(db_path, sql, *args):
    conn = sqlite3.connect(db_path)

    try:
        return conn.execute(sql, args).fetchone()[0]
    finally:
        conn.close()


def rows(db_path, sql, *args):
    conn = sqlite3.connect(db_path)

    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def login(client, email, password=seed_db.SAMPLE_PASSWORD):
    return client.post(
        "/login",
        data={
            "email": email,
            "password": password,
        },
    )


def logout(client):
    return client.post("/logout")


def test_friendships(db_path):
    reset_database(db_path)
    client = app.test_client()

    login(client, "maya.chen@example.com")

    # Maya's accepted friends, received request, and suggestions.
    page = client.get("/friendships")
    text = page.get_data(as_text=True)

    assert page.status_code == 200
    assert "jordan_reyes" in text
    assert "priya_nair" in text
    assert "nina_petrova" in text
    assert "liam_oconnor" in text
    assert "sofia_martinez" in text

    # A user cannot request themself.
    client.post("/friend-requests/1")

    assert scalar(
        db_path,
        """
        SELECT COUNT(*)
        FROM Friendships
        WHERE userID1 = 1 AND userID2 = 1
        """,
    ) == 0

    # Maya sends Liam a request.
    response = client.post("/friend-requests/4")

    assert response.status_code == 302

    assert scalar(
        db_path,
        """
        SELECT status
        FROM Friendships
        WHERE userID1 = 1 AND userID2 = 4
        """,
    ) == 0

    # Duplicate requests are prevented.
    client.post("/friend-requests/4")

    assert scalar(
        db_path,
        """
        SELECT COUNT(*)
        FROM Friendships
        WHERE userID1 = 1 AND userID2 = 4
        """,
    ) == 1

    # Maya cannot accept a request sent to another user.
    client.post("/friend-requests/8/accept")

    assert scalar(
        db_path,
        """
        SELECT status
        FROM Friendships
        WHERE userID1 = 8 AND userID2 = 11
        """,
    ) == 0

    # Liam rejects Maya's request.
    logout(client)
    login(client, "liam.oconnor@example.com")

    response = client.post("/friend-requests/1/reject")

    assert response.status_code == 302

    assert scalar(
        db_path,
        """
        SELECT COUNT(*)
        FROM Friendships
        WHERE userID1 = 1 AND userID2 = 4
        """,
    ) == 0

    # Maya accepts Nina's existing request.
    logout(client)
    login(client, "maya.chen@example.com")

    response = client.post("/friend-requests/15/accept")

    assert response.status_code == 302

    assert scalar(
        db_path,
        """
        SELECT status
        FROM Friendships
        WHERE userID1 = 15 AND userID2 = 1
        """,
    ) == 1

    # Maya removes Nina.
    response = client.post("/friends/15/remove")

    assert response.status_code == 302

    assert scalar(
        db_path,
        """
        SELECT COUNT(*)
        FROM Friendships
        WHERE
            (userID1 = 1 AND userID2 = 15)
            OR
            (userID1 = 15 AND userID2 = 1)
        """,
    ) == 0

    print("Friendship checks passed.")


def test_messages(db_path):
    reset_database(db_path)
    client = app.test_client()

    login(client, "maya.chen@example.com")

    # Maya can view accepted friends as message recipients.
    page = client.get("/messages")
    text = page.get_data(as_text=True)

    assert page.status_code == 200
    assert "jordan_reyes" in text
    assert "priya_nair" in text

    # Maya can open a conversation with Jordan.
    response = client.get("/messages/2")

    assert response.status_code == 200
    assert "Ramen on Friday" in response.get_data(as_text=True)

    # Maya can send Jordan a message.
    response = client.post(
        "/messages/2",
        data={"content": "  New test message  "},
    )

    assert response.status_code == 302

    message_id = scalar(
        db_path,
        """
        SELECT messageID
        FROM Messages
        WHERE senderID = 1
          AND receiverID = 2
          AND messageContent = 'New test message'
        """,
    )

    assert message_id is not None

    # Maya cannot message a non-friend.
    response = client.post(
        "/messages/5",
        data={"content": "Unauthorized message"},
    )

    assert response.status_code == 403

    # Maya cannot delete a message sent by Jordan.
    response = client.post("/messages/2/delete")

    assert response.status_code == 403

    assert scalar(
        db_path,
        """
        SELECT COUNT(*)
        FROM Messages
        WHERE messageID = 2
        """,
    ) == 1

    # Maya can delete her own message.
    response = client.post(
        f"/messages/{message_id}/delete"
    )

    assert response.status_code == 302

    assert scalar(
        db_path,
        """
        SELECT COUNT(*)
        FROM Messages
        WHERE messageID = ?
        """,
        message_id,
    ) == 0

    print("Message checks passed.")


def test_profiles(db_path):
    reset_database(db_path)
    client = app.test_client()

    # Duplicate email is rejected.
    response = client.post(
        "/register",
        data={
            "username": "new_unique_name",
            "email": "maya.chen@example.com",
            "password": "Password123!",
            "bio": "Test bio",
        },
    )

    assert response.status_code == 200

    assert scalar(
        db_path,
        """
        SELECT COUNT(*)
        FROM Users
        """,
    ) == 15

    # Create a new account.
    response = client.post(
        "/register",
        data={
            "username": "test_user",
            "email": "test@example.com",
            "password": "Password123!",
            "bio": "Original bio",
        },
    )

    assert response.status_code == 302

    new_user_id = scalar(
        db_path,
        """
        SELECT userID
        FROM Users
        WHERE email = 'test@example.com'
        """,
    )

    assert new_user_id is not None

    # Login using the new account.
    response = login(
        client,
        "test@example.com",
        "Password123!",
    )

    assert response.status_code == 302

    # Edit profile.
    response = client.post(
        "/profile/edit",
        data={
            "username": "updated_user",
            "email": "updated@example.com",
            "bio": "Updated bio",
        },
    )

    assert response.status_code == 302

    updated_profile = rows(
        db_path,
        """
        SELECT username, email, bio
        FROM Users
        WHERE userID = ?
        """,
        new_user_id,
    )[0]

    assert updated_profile == (
        "updated_user",
        "updated@example.com",
        "Updated bio",
    )

    # Delete the new account.
    response = client.post("/profile/delete")

    assert response.status_code == 302

    assert scalar(
        db_path,
        """
        SELECT COUNT(*)
        FROM Users
        WHERE userID = ?
        """,
        new_user_id,
    ) == 0

    # Deletion ends the login session.
    assert client.get("/").status_code == 302

    # Test deleting a seeded user with related records.
    reset_database(db_path)
    client = app.test_client()

    login(client, "maya.chen@example.com")

    response = client.post("/profile/delete")

    assert response.status_code == 302

    assert scalar(
        db_path,
        "SELECT COUNT(*) FROM Users WHERE userID = 1",
    ) == 0

    assert scalar(
        db_path,
        """
        SELECT COUNT(*)
        FROM Messages
        WHERE senderID = 1 OR receiverID = 1
        """,
    ) == 0

    assert scalar(
        db_path,
        """
        SELECT COUNT(*)
        FROM Friendships
        WHERE userID1 = 1 OR userID2 = 1
        """,
    ) == 0

    assert scalar(
        db_path,
        """
        SELECT COUNT(*)
        FROM Posts
        WHERE userID = 1
        """,
    ) == 0

    assert scalar(
        db_path,
        """
        SELECT COUNT(*)
        FROM Comments
        WHERE userID = 1
        """,
    ) == 0

    assert scalar(
        db_path,
        """
        SELECT COUNT(*)
        FROM Likes
        WHERE userID = 1
        """,
    ) == 0

    # The manual account deletion should not leave broken FKs.
    assert rows(
        db_path,
        "PRAGMA foreign_key_check",
    ) == []

    print("Profile checks passed.")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "social.db"

        app.config.update(
            DATABASE=db_path,
            TESTING=True,
            SECRET_KEY="test-secret-key",
        )

        test_friendships(db_path)
        test_messages(db_path)
        test_profiles(db_path)

    print("All feature checks passed.")


if __name__ == "__main__":
    main()
