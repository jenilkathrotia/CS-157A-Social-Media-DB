import os
import secrets
import sqlite3
from datetime import date, datetime
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


MAX_POST_LENGTH = 1000
MAX_MESSAGE_LENGTH = 600
MAX_BIO_LENGTH = 600

DUMMY_HASH = generate_password_hash(
    secrets.token_hex(16),
    method="pbkdf2:sha256:600000",
)

app = Flask(__name__)

app.config.update(
    DATABASE=Path(__file__).with_name("social.db"),
    SECRET_KEY=os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
)


# ----------------------------------------------------------------------
# Database
# ----------------------------------------------------------------------

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")

    return g.db


@app.teardown_appcontext
def close_db(_error):
    db = g.pop("db", None)

    if db is not None:
        db.close()


# ----------------------------------------------------------------------
# Authentication helpers
# ----------------------------------------------------------------------

@app.before_request
def load_user():
    user_id = session.get("userID")

    g.user = (
        get_db()
        .execute(
            """
            SELECT userID, username
            FROM Users
            WHERE userID = ?
            """,
            (user_id,),
        )
        .fetchone()
        if user_id
        else None
    )


def login_required(view):
    @wraps(view)
    def wrapped(**kwargs):
        if g.user is None:
            return redirect(url_for("login"))

        return view(**kwargs)

    return wrapped


def are_friends(user_id1, user_id2):
    friendship = get_db().execute(
        """
        SELECT 1
        FROM Friendships
        WHERE status = 1
          AND (
                (userID1 = ? AND userID2 = ?)
                OR
                (userID1 = ? AND userID2 = ?)
          )
        """,
        (user_id1, user_id2, user_id2, user_id1),
    ).fetchone()

    return friendship is not None


# ----------------------------------------------------------------------
# Post helpers
# ----------------------------------------------------------------------

def get_own_post(post_id):
    post = get_db().execute(
        """
        SELECT *
        FROM Posts
        WHERE postID = ?
        """,
        (post_id,),
    ).fetchone()

    if post is None:
        abort(404)

    if post["userID"] != g.user["userID"]:
        abort(403)

    return post


def submitted_content():
    content = request.form.get("content", "").strip()

    if not content:
        flash("Post cannot be empty.", "error")
        return None

    if len(content) > MAX_POST_LENGTH:
        flash(
            f"Post must be {MAX_POST_LENGTH} characters or fewer.",
            "error",
        )
        return None

    return content


# ----------------------------------------------------------------------
# Login, logout, and registration
# ----------------------------------------------------------------------

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = get_db().execute(
            """
            SELECT userID, password
            FROM Users
            WHERE email = ?
            """,
            (email,),
        ).fetchone()

        stored_hash = user["password"] if user else DUMMY_HASH

        if check_password_hash(stored_hash, password) and user:
            session.clear()
            session["userID"] = user["userID"]

            return redirect(url_for("feed"))

        flash("Incorrect email or password.", "error")

    return render_template("login.html")


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        bio = request.form.get("bio", "").strip()

        if not username or not email or not password:
            flash(
                "Username, email, and password are required.",
                "error",
            )

        elif len(bio) > MAX_BIO_LENGTH:
            flash(
                f"Bio must be {MAX_BIO_LENGTH} characters or fewer.",
                "error",
            )

        else:
            password_hash = generate_password_hash(
                password,
                method="pbkdf2:sha256:600000",
            )

            try:
                db = get_db()

                with db:
                    db.execute(
                        """
                        INSERT INTO Users (
                            username,
                            email,
                            password,
                            bio,
                            joinDate
                        )
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            username,
                            email,
                            password_hash,
                            bio,
                            date.today().isoformat(),
                        ),
                    )

                flash(
                    "Account created. You can now log in.",
                    "success",
                )

                return redirect(url_for("login"))

            except sqlite3.IntegrityError:
                flash(
                    "Username or email is already in use.",
                    "error",
                )

    return render_template("register.html")


# ----------------------------------------------------------------------
# Feed and user posts
# ----------------------------------------------------------------------

@app.get("/")
@login_required
def feed():
    posts = get_db().execute(
        """
        SELECT
            p.postID,
            p.userID,
            p.content,
            p.postDate,
            u.username,
            COUNT(DISTINCT l.userID) AS likeCount,
            COUNT(DISTINCT c.commentID) AS commentCount,
            EXISTS(
                SELECT 1
                FROM Likes
                WHERE postID = p.postID
                  AND userID = :me
            ) AS likedByMe
        FROM Posts p
        JOIN Users u
          ON u.userID = p.userID
        LEFT JOIN Likes l
          ON l.postID = p.postID
        LEFT JOIN Comments c
          ON c.postID = p.postID
        WHERE p.userID = :me
           OR p.userID IN (
                SELECT userID2
                FROM Friendships
                WHERE userID1 = :me
                  AND status = 1

                UNION

                SELECT userID1
                FROM Friendships
                WHERE userID2 = :me
                  AND status = 1
           )
        GROUP BY
            p.postID,
            p.userID,
            p.content,
            p.postDate,
            u.username
        ORDER BY p.postDate DESC, p.postID DESC
        """,
        {"me": g.user["userID"]},
    ).fetchall()

    return render_template(
        "posts.html",
        title="Your feed",
        posts=posts,
        show_form=True,
        max_length=MAX_POST_LENGTH,
    )


@app.get("/users/<int:user_id>/posts")
@login_required
def user_posts(user_id):
    author = get_db().execute(
        """
        SELECT userID, username, bio, joinDate
        FROM Users
        WHERE userID = ?
        """,
        (user_id,),
    ).fetchone()

    if author is None:
        abort(404)

    posts = get_db().execute(
        """
        SELECT
            p.postID,
            p.userID,
            p.content,
            p.postDate,
            u.username,
            COUNT(DISTINCT l.userID) AS likeCount,
            COUNT(DISTINCT c.commentID) AS commentCount,
            EXISTS(
                SELECT 1
                FROM Likes
                WHERE postID = p.postID
                  AND userID = ?
            ) AS likedByMe
        FROM Posts p
        JOIN Users u
          ON u.userID = p.userID
        LEFT JOIN Likes l
          ON l.postID = p.postID
        LEFT JOIN Comments c
          ON c.postID = p.postID
        WHERE p.userID = ?
        GROUP BY
            p.postID,
            p.userID,
            p.content,
            p.postDate,
            u.username
        ORDER BY p.postDate DESC, p.postID DESC
        """,
        (g.user["userID"], user_id),
    ).fetchall()

    profile_friends = get_db().execute(
        """
        SELECT u.userID, u.username
        FROM Friendships f
        JOIN Users u
          ON u.userID =
             CASE
                WHEN f.userID1 = :profile
                THEN f.userID2
                ELSE f.userID1
             END
        WHERE f.status = 1
          AND (
                f.userID1 = :profile
                OR f.userID2 = :profile
          )
          AND u.userID != :me
          AND u.userID != :profile
        ORDER BY u.username
        """,
        {
            "profile": user_id,
            "me": g.user["userID"],
        },
    ).fetchall()

    return render_template(
        "posts.html",
        title=f"Posts by {author['username']}",
        posts=posts,
        show_form=False,
        max_length=MAX_POST_LENGTH,
        profile_friends=profile_friends,
        profile=author,
    )


# ----------------------------------------------------------------------
# Post create, edit, and delete
# ----------------------------------------------------------------------

@app.post("/posts")
@login_required
def create_post():
    content = submitted_content()

    if content:
        db = get_db()

        with db:
            db.execute(
                """
                INSERT INTO Posts (
                    userID,
                    content,
                    postDate
                )
                VALUES (?, ?, ?)
                """,
                (
                    g.user["userID"],
                    content,
                    date.today().isoformat(),
                ),
            )

        flash("Post shared.", "success")

    return redirect(url_for("feed"))


@app.route("/posts/<int:post_id>/edit", methods=["GET", "POST"])
@login_required
def edit_post(post_id):
    post = get_own_post(post_id)

    if request.method == "POST":
        content = submitted_content()

        if content:
            db = get_db()

            with db:
                db.execute(
                    """
                    UPDATE Posts
                    SET content = ?
                    WHERE postID = ?
                    """,
                    (content, post_id),
                )

            flash("Post updated.", "success")
            return redirect(url_for("feed"))

    return render_template(
        "edit_post.html",
        post=post,
        content=request.form.get("content", post["content"]),
        max_length=MAX_POST_LENGTH,
    )


@app.post("/posts/<int:post_id>/delete")
@login_required
def delete_post(post_id):
    get_own_post(post_id)

    db = get_db()

    with db:
        db.execute(
            "DELETE FROM Comments WHERE postID = ?",
            (post_id,),
        )

        db.execute(
            "DELETE FROM Likes WHERE postID = ?",
            (post_id,),
        )

        db.execute(
            "DELETE FROM Posts WHERE postID = ?",
            (post_id,),
        )

    flash("Post deleted.", "success")
    return redirect(url_for("feed"))


# ----------------------------------------------------------------------
# Comments
# ----------------------------------------------------------------------

@app.route("/posts/<int:post_id>/comments", methods=["GET", "POST"])
@login_required
def post_comments(post_id):
    post = get_db().execute(
        """
        SELECT
            p.postID,
            p.userID,
            u.username
        FROM Posts p
        JOIN Users u
          ON u.userID = p.userID
        WHERE p.postID = ?
        """,
        (post_id,),
    ).fetchone()

    if post is None:
        abort(404)

    if request.method == "POST":
        content = request.form.get("content", "").strip()

        if not content:
            flash("Comment cannot be empty.", "error")

        elif len(content) > MAX_POST_LENGTH:
            flash(
                f"Comment must be {MAX_POST_LENGTH} characters or fewer.",
                "error",
            )

        else:
            db = get_db()

            with db:
                db.execute(
                    """
                    INSERT INTO Comments (
                        postID,
                        userID,
                        content,
                        commentDate
                    )
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        post_id,
                        g.user["userID"],
                        content,
                        datetime.now().isoformat(timespec="seconds"),
                    ),
                )

            flash("Comment added.", "success")

        return redirect(
            url_for("post_comments", post_id=post_id)
        )

    comments = get_db().execute(
        """
        SELECT
            c.commentID,
            c.content,
            c.commentDate,
            u.userID,
            u.username
        FROM Comments c
        JOIN Users u
          ON u.userID = c.userID
        WHERE c.postID = ?
        ORDER BY c.commentDate ASC, c.commentID ASC
        """,
        (post_id,),
    ).fetchall()

    return render_template(
        "comments.html",
        post=post,
        comments=comments,
        max_length=MAX_POST_LENGTH,
    )


@app.post("/comments/<int:comment_id>/delete")
@login_required
def delete_comment(comment_id):
    db = get_db()

    comment = db.execute(
        """
        SELECT
            c.commentID,
            c.userID AS commentOwnerID,
            c.postID,
            p.userID AS postOwnerID
        FROM Comments c
        JOIN Posts p
          ON p.postID = c.postID
        WHERE c.commentID = ?
        """,
        (comment_id,),
    ).fetchone()

    if comment is None:
        abort(404)

    allowed = (
        g.user["userID"] == comment["commentOwnerID"]
        or g.user["userID"] == comment["postOwnerID"]
    )

    if not allowed:
        abort(403)

    with db:
        db.execute(
            """
            DELETE FROM Comments
            WHERE commentID = ?
            """,
            (comment_id,),
        )

    flash("Comment deleted.", "success")

    return redirect(
        url_for(
            "post_comments",
            post_id=comment["postID"],
        )
    )


# ----------------------------------------------------------------------
# Likes
# ----------------------------------------------------------------------

@app.get("/posts/<int:post_id>/likes")
@login_required
def post_likes(post_id):
    post = get_db().execute(
        """
        SELECT p.postID, u.username
        FROM Posts p
        JOIN Users u
          ON u.userID = p.userID
        WHERE p.postID = ?
        """,
        (post_id,),
    ).fetchone()

    if post is None:
        abort(404)

    users = get_db().execute(
        """
        SELECT u.userID, u.username
        FROM Likes l
        JOIN Users u
          ON u.userID = l.userID
        WHERE l.postID = ?
        ORDER BY u.username
        """,
        (post_id,),
    ).fetchall()

    return render_template(
        "likes.html",
        post=post,
        users=users,
    )


@app.post("/posts/<int:post_id>/like")
@login_required
def toggle_like(post_id):
    post = get_db().execute(
        """
        SELECT userID
        FROM Posts
        WHERE postID = ?
        """,
        (post_id,),
    ).fetchone()

    if post is None:
        abort(404)

    if post["userID"] == g.user["userID"]:
        abort(403)

    db = get_db()

    with db:
        existing = db.execute(
            """
            SELECT 1
            FROM Likes
            WHERE postID = ?
              AND userID = ?
            """,
            (post_id, g.user["userID"]),
        ).fetchone()

        if existing:
            db.execute(
                """
                DELETE FROM Likes
                WHERE postID = ?
                  AND userID = ?
                """,
                (post_id, g.user["userID"]),
            )

        else:
            db.execute(
                """
                INSERT INTO Likes (
                    postID,
                    userID,
                    LikeDate
                )
                VALUES (?, ?, ?)
                """,
                (
                    post_id,
                    g.user["userID"],
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )

    return redirect(request.referrer or url_for("feed"))


# ----------------------------------------------------------------------
# Friendships
# ----------------------------------------------------------------------

@app.get("/friendships")
@login_required
def friendships():
    db = get_db()
    me = g.user["userID"]

    friends = db.execute(
        """
        SELECT
            u.userID,
            u.username,
            f.friendshipDate
        FROM Friendships f
        JOIN Users u
          ON u.userID =
             CASE
                WHEN f.userID1 = :me
                THEN f.userID2
                ELSE f.userID1
             END
        WHERE f.status = 1
          AND (
                f.userID1 = :me
                OR f.userID2 = :me
          )
        ORDER BY u.username
        """,
        {"me": me},
    ).fetchall()

    incoming = db.execute(
        """
        SELECT
            u.userID,
            u.username,
            f.friendshipDate
        FROM Friendships f
        JOIN Users u
          ON u.userID = f.userID1
        WHERE f.userID2 = :me
          AND f.status = 0
        ORDER BY f.friendshipDate DESC
        """,
        {"me": me},
    ).fetchall()

    outgoing = db.execute(
        """
        SELECT
            u.userID,
            u.username,
            f.friendshipDate
        FROM Friendships f
        JOIN Users u
          ON u.userID = f.userID2
        WHERE f.userID1 = :me
          AND f.status = 0
        ORDER BY f.friendshipDate DESC
        """,
        {"me": me},
    ).fetchall()

    suggestions = db.execute(
        """
        WITH friend_edges AS (
            SELECT
                userID1 AS personID,
                userID2 AS friendID
            FROM Friendships
            WHERE status = 1

            UNION ALL

            SELECT
                userID2 AS personID,
                userID1 AS friendID
            FROM Friendships
            WHERE status = 1
        ),
        my_friends AS (
            SELECT friendID
            FROM friend_edges
            WHERE personID = :me
        )
        SELECT
            u.userID,
            u.username,
            COUNT(DISTINCT mf.friendID) AS mutualCount
        FROM my_friends mf
        JOIN friend_edges fe
          ON fe.personID = mf.friendID
        JOIN Users u
          ON u.userID = fe.friendID
        WHERE fe.friendID <> :me
          AND NOT EXISTS (
                SELECT 1
                FROM Friendships existing
                WHERE (
                    existing.userID1 = :me
                    AND existing.userID2 = fe.friendID
                )
                OR (
                    existing.userID2 = :me
                    AND existing.userID1 = fe.friendID
                )
          )
        GROUP BY u.userID, u.username
        ORDER BY mutualCount DESC, u.username
        """,
        {"me": me},
    ).fetchall()

    return render_template(
        "friendships.html",
        friends=friends,
        incoming=incoming,
        outgoing=outgoing,
        suggestions=suggestions,
    )


@app.post("/friend-requests/<int:user_id>")
@login_required
def send_friend_request(user_id):
    me = g.user["userID"]

    if user_id == me:
        flash(
            "You cannot send a friend request to yourself.",
            "error",
        )
        return redirect(url_for("friendships"))

    db = get_db()

    target = db.execute(
        """
        SELECT userID
        FROM Users
        WHERE userID = ?
        """,
        (user_id,),
    ).fetchone()

    if target is None:
        abort(404)

    try:
        with db:
            db.execute(
                """
                INSERT INTO Friendships (
                    userID1,
                    userID2,
                    status,
                    friendshipDate
                )
                VALUES (?, ?, 0, ?)
                """,
                (
                    me,
                    user_id,
                    date.today().isoformat(),
                ),
            )

        flash("Friend request sent.", "success")

    except sqlite3.IntegrityError:
        flash(
            "A friendship or friend request already exists.",
            "error",
        )

    return redirect(url_for("friendships"))


@app.post("/friend-requests/<int:sender_id>/accept")
@login_required
def accept_friend_request(sender_id):
    db = get_db()

    with db:
        result = db.execute(
            """
            UPDATE Friendships
            SET status = 1,
                friendshipDate = ?
            WHERE userID1 = ?
              AND userID2 = ?
              AND status = 0
            """,
            (
                date.today().isoformat(),
                sender_id,
                g.user["userID"],
            ),
        )

    if result.rowcount == 0:
        flash("Friend request was not found.", "error")
    else:
        flash("Friend request accepted.", "success")

    return redirect(url_for("friendships"))


@app.post("/friend-requests/<int:sender_id>/reject")
@login_required
def reject_friend_request(sender_id):
    db = get_db()

    with db:
        result = db.execute(
            """
            DELETE FROM Friendships
            WHERE userID1 = ?
              AND userID2 = ?
              AND status = 0
            """,
            (
                sender_id,
                g.user["userID"],
            ),
        )

    if result.rowcount == 0:
        flash("Friend request was not found.", "error")
    else:
        flash("Friend request rejected.", "success")

    return redirect(url_for("friendships"))


@app.post("/friends/<int:user_id>/remove")
@login_required
def remove_friend(user_id):
    me = g.user["userID"]
    db = get_db()

    with db:
        result = db.execute(
            """
            DELETE FROM Friendships
            WHERE status = 1
              AND (
                    (userID1 = ? AND userID2 = ?)
                    OR
                    (userID1 = ? AND userID2 = ?)
              )
            """,
            (me, user_id, user_id, me),
        )

    if result.rowcount == 0:
        flash("Friendship was not found.", "error")
    else:
        flash("Friend removed.", "success")

    return redirect(url_for("friendships"))


# ----------------------------------------------------------------------
# Messages
# ----------------------------------------------------------------------

@app.get("/messages")
@login_required
def messages():
    friends = get_db().execute(
        """
        SELECT u.userID, u.username
        FROM Friendships f
        JOIN Users u
          ON u.userID =
             CASE
                WHEN f.userID1 = :me
                THEN f.userID2
                ELSE f.userID1
             END
        WHERE f.status = 1
          AND (
                f.userID1 = :me
                OR f.userID2 = :me
          )
        ORDER BY u.username
        """,
        {"me": g.user["userID"]},
    ).fetchall()

    return render_template(
        "messages.html",
        friends=friends,
    )


@app.route("/messages/<int:user_id>", methods=["GET", "POST"])
@login_required
def conversation(user_id):
    me = g.user["userID"]

    other_user = get_db().execute(
        """
        SELECT userID, username
        FROM Users
        WHERE userID = ?
        """,
        (user_id,),
    ).fetchone()

    if other_user is None:
        abort(404)

    if not are_friends(me, user_id):
        abort(403)

    if request.method == "POST":
        content = request.form.get("content", "").strip()

        if not content:
            flash("Message cannot be empty.", "error")

        elif len(content) > MAX_MESSAGE_LENGTH:
            flash(
                f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.",
                "error",
            )

        else:
            db = get_db()

            with db:
                db.execute(
                    """
                    INSERT INTO Messages (
                        senderID,
                        receiverID,
                        messageContent,
                        sentDate
                    )
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        me,
                        user_id,
                        content,
                        datetime.now().isoformat(timespec="seconds"),
                    ),
                )

            flash("Message sent.", "success")

        return redirect(
            url_for("conversation", user_id=user_id)
        )

    conversation_messages = get_db().execute(
        """
        SELECT
            m.messageID,
            m.senderID,
            m.receiverID,
            m.messageContent,
            m.sentDate,
            u.username AS senderUsername
        FROM Messages m
        JOIN Users u
          ON u.userID = m.senderID
        WHERE (
            m.senderID = ?
            AND m.receiverID = ?
        )
        OR (
            m.senderID = ?
            AND m.receiverID = ?
        )
        ORDER BY m.sentDate ASC, m.messageID ASC
        """,
        (me, user_id, user_id, me),
    ).fetchall()

    return render_template(
        "conversation.html",
        other_user=other_user,
        messages=conversation_messages,
        max_length=MAX_MESSAGE_LENGTH,
    )


@app.post("/messages/<int:message_id>/delete")
@login_required
def delete_message(message_id):
    db = get_db()

    message = db.execute(
        """
        SELECT
            messageID,
            senderID,
            receiverID
        FROM Messages
        WHERE messageID = ?
        """,
        (message_id,),
    ).fetchone()

    if message is None:
        abort(404)

    if message["senderID"] != g.user["userID"]:
        abort(403)

    other_user_id = message["receiverID"]

    with db:
        db.execute(
            """
            DELETE FROM Messages
            WHERE messageID = ?
            """,
            (message_id,),
        )

    flash("Message deleted.", "success")

    return redirect(
        url_for(
            "conversation",
            user_id=other_user_id,
        )
    )


# ----------------------------------------------------------------------
# Profile editing and deletion
# ----------------------------------------------------------------------

@app.route("/profile/edit", methods=["GET", "POST"])
@login_required
def edit_profile():
    db = get_db()

    profile = db.execute(
        """
        SELECT
            userID,
            username,
            email,
            bio
        FROM Users
        WHERE userID = ?
        """,
        (g.user["userID"],),
    ).fetchone()

    if profile is None:
        abort(404)

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        bio = request.form.get("bio", "").strip()

        if not username or not email:
            flash(
                "Username and email are required.",
                "error",
            )

        elif len(bio) > MAX_BIO_LENGTH:
            flash(
                f"Bio must be {MAX_BIO_LENGTH} characters or fewer.",
                "error",
            )

        else:
            try:
                with db:
                    db.execute(
                        """
                        UPDATE Users
                        SET username = ?,
                            email = ?,
                            bio = ?
                        WHERE userID = ?
                        """,
                        (
                            username,
                            email,
                            bio,
                            g.user["userID"],
                        ),
                    )

                flash("Profile updated.", "success")

                return redirect(
                    url_for(
                        "user_posts",
                        user_id=g.user["userID"],
                    )
                )

            except sqlite3.IntegrityError:
                flash(
                    "Username or email is already in use.",
                    "error",
                )

    return render_template(
        "edit_profile.html",
        profile=profile,
    )


@app.post("/profile/delete")
@login_required
def delete_profile():
    me = g.user["userID"]
    db = get_db()

    with db:
        db.execute(
            """
            DELETE FROM Messages
            WHERE senderID = ?
               OR receiverID = ?
            """,
            (me, me),
        )

        db.execute(
            """
            DELETE FROM Friendships
            WHERE userID1 = ?
               OR userID2 = ?
            """,
            (me, me),
        )

        db.execute(
            """
            DELETE FROM Likes
            WHERE userID = ?
               OR postID IN (
                    SELECT postID
                    FROM Posts
                    WHERE userID = ?
               )
            """,
            (me, me),
        )

        db.execute(
            """
            DELETE FROM Comments
            WHERE userID = ?
               OR postID IN (
                    SELECT postID
                    FROM Posts
                    WHERE userID = ?
               )
            """,
            (me, me),
        )

        db.execute(
            """
            DELETE FROM Posts
            WHERE userID = ?
            """,
            (me,),
        )

        db.execute(
            """
            DELETE FROM Users
            WHERE userID = ?
            """,
            (me,),
        )

    session.clear()
    flash("Account deleted.", "success")

    return redirect(url_for("login"))
