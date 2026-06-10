"""Seed legacy KLA/Kla Konnect users: citizen role by default, superadmin for superadmin@email.com.

Revision ID: 031
Revises: 030
Create Date: 2026-04-02

All imported users get a bcrypt placeholder password (see MIGRATION_PLACEHOLDER_PASSWORD below).
They should reset password or you should rotate hashes after deploy.

Requires: bcrypt (see requirements.txt) when running ``alembic upgrade``.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Sequence, Union

import sqlalchemy as sa
from alembic import op

# Change after first login or via admin; documented in migration docstring.
MIGRATION_PLACEHOLDER_PASSWORD = "MigratedUser2026!"

revision: str = "031"
down_revision: Union[str, None] = "030"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Source: legacy user export (userid, firstname, lastname, email, phone, mobile, fcmid, issuperadmin, ...)
_LEGACY_USERS_JSON = r"""
[
{"userid":"1b0aada4-bbda-11f0-af80-8a86cb26ad6d","firstname":"Super","lastname":"Admin","fcmid":"","username":"superadmin","email":"superadmin@email.com","gender":"M","phone":"+256781777888","mobile":"+256781777888","issuperadmin":true,"isadmin":true,"isengineer":true,"isclerk":true,"iscitizen":true,"status":"1"},
{"userid":"db9e1e9c-16df-11f1-93db-1ed713bbbc93","firstname":"Sandra ","lastname":"Ampeire ","fcmid":"","username":"sandiehessed89@gmail.com","email":"sandiehessed89@gmail.com","gender":"N/A","phone":"256774576036","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"0f61a6b4-0712-11f1-815b-d657d2e1a952","firstname":"Peter","lastname":"Paul ","fcmid":"","username":"pwanyama@kcca.go.ug","email":"pwanyama@kcca.go.ug","gender":"N/A","phone":"256782358141","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"ee6064e6-dcdc-11f0-af4e-06c608bc5209","firstname":"Elly","lastname":"MUKASA","fcmid":"","username":"ekmukasa@gmail.com","email":"ekmukasa@gmail.com","gender":"N/A","phone":"256772787203","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"f62de348-001c-11f1-bff8-361da8dcc543","firstname":"Denis","lastname":"Ogwal","fcmid":"","username":"ogwaldenis16@gmail.com","email":"ogwaldenis16@gmail.com","gender":"N/A","phone":"256787045644","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"aa744ee0-0712-11f1-bcc9-86505373963a","firstname":"H22","lastname":"Wasswa","fcmid":"","username":"hasanwaswa@gmail.com","email":"hasanwaswa@gmail.com","gender":"N/A","phone":"256704484576","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"df499148-0708-11f1-bcc9-86505373963a","firstname":"Tim","lastname":"Wandera","fcmid":"","username":"timwandera@gmail.com","email":"timwandera@gmail.com","gender":"N/A","phone":"256772865260","mobile":"","issuperadmin":false,"isadmin":true,"isengineer":true,"isclerk":true,"iscitizen":true,"status":"1"},
{"userid":"9400c768-0714-11f1-815b-d657d2e1a952","firstname":"Monica","lastname":"Nyakaisiki ","fcmid":"","username":"mnyakaisiki@kcca.go.ug","email":"mnyakaisiki@kcca.go.ug","gender":"N/A","phone":"256782951393","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"a93d1a40-0e63-11f1-bcc9-86505373963a","firstname":"Dratele ","lastname":"Philliam ","fcmid":"","username":"dratelephilliam15@gmail.com","email":"dratelephilliam15@gmail.com","gender":"N/A","phone":"256780977381","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"fb182b18-f6ab-11f0-abd6-361da8dcc543","firstname":"Test","lastname":"Testing","fcmid":"","username":"akahwa@kcca.go.ug","email":"akahwa@kcca.go.ug","gender":"N/A","phone":"256719001162","mobile":"","issuperadmin":false,"isadmin":true,"isengineer":true,"isclerk":true,"iscitizen":true,"status":"1"},
{"userid":"be4376c0-0e66-11f1-815b-d657d2e1a952","firstname":"Dratele ","lastname":"Philliam ","fcmid":"","username":"Dratelephilliam078@gmail.com","email":"Dratelephilliam078@gmail.com","gender":"N/A","phone":"256757406824","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"43cd7858-0698-11f1-815b-d657d2e1a952","firstname":"Fortunate ","lastname":"","fcmid":"","username":"Biirafortunata@gmail.com","email":"Biirafortunata@gmail.com","gender":"N/A","phone":"256772341894","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"ef00548c-16df-11f1-8e86-3251fadddc59","firstname":"Clare","lastname":"Asiimwe","fcmid":"","username":"asiimweclare@gmail.com","email":"asiimweclare@gmail.com","gender":"N/A","phone":"256773015532","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"55e741c8-070f-11f1-bcc9-86505373963a","firstname":"Paulo","lastname":"B","fcmid":"","username":"prusoke@kcca.go.ug","email":"prusoke@kcca.go.ug","gender":"N/A","phone":"256772643488","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"674c2528-070f-11f1-815b-d657d2e1a952","firstname":"Adam","lastname":"Ssengooba","fcmid":"","username":"assengooba@kcca.go.ug","email":"assengooba@kcca.go.ug","gender":"N/A","phone":"256701145123","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"688d5e02-070f-11f1-bcc9-86505373963a","firstname":"Andrew","lastname":"Sserunjogi","fcmid":"","username":"asserunjogi@kcca.go.ug","email":"asserunjogi@kcca.go.ug","gender":"N/A","phone":"256701473245","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"7385897e-070f-11f1-bcc9-86505373963a","firstname":"Sheba","lastname":"Bukenya","fcmid":"","username":"sbukenya@kcca.go.ug","email":"sbukenya@kcca.go.ug","gender":"N/A","phone":"256702496813","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"83e01276-070f-11f1-815b-d657d2e1a952","firstname":"Abasi ","lastname":"Kirigwajjo ","fcmid":"","username":"abasikirigwajjo@gmail.com","email":"abasikirigwajjo@gmail.com","gender":"N/A","phone":"256772823708","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"b0b9f064-070f-11f1-815b-d657d2e1a952","firstname":"John Mary","lastname":"Kaweesi","fcmid":"","username":"jkaweesi@kcca.go.ug","email":"jkaweesi@kcca.go.ug","gender":"N/A","phone":"256782124408","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"c19c7154-070f-11f1-815b-d657d2e1a952","firstname":"Duncan","lastname":"Mukoza","fcmid":"","username":"mdmukoza@gmail.com","email":"mdmukoza@gmail.com","gender":"N/A","phone":"256778714743","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"af4f2e7e-070f-11f1-bcc9-86505373963a","firstname":"Patrick","lastname":"Kaweesa","fcmid":"","username":"pkaweesa@kcca.go.ug","email":"pkaweesa@kcca.go.ug","gender":"N/A","phone":"256075707666","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":true,"isclerk":true,"iscitizen":true,"status":"1"},
{"userid":"01e9756c-0711-11f1-bcc9-86505373963a","firstname":"Hassan","lastname":"Hussein","fcmid":"","username":"nyendehassan222@gmail.com","email":"nyendehassan222@gmail.com","gender":"N/A","phone":"256750613325","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"20dbb408-0711-11f1-815b-d657d2e1a952","firstname":"Justus ","lastname":"Akankwasa ","fcmid":"","username":"jakankwasa@kcca.go.ug","email":"jakankwasa@kcca.go.ug","gender":"N/A","phone":"256772631749","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"23caef12-0711-11f1-815b-d657d2e1a952","firstname":"Eng. Ronald","lastname":"Kyobe Ssebanenya","fcmid":"","username":"rsebanenya@gmail.com","email":"rsebanenya@gmail.com","gender":"N/A","phone":"","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"0e2d9826-dceb-11f0-af4e-06c608bc5209","firstname":"Stella","lastname":"Abaasa","fcmid":"","username":"abaasastella@gmail.com","email":"abaasastella@gmail.com","gender":"N/A","phone":"256789131063","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"6a2f5b16-bbec-11f0-a4dd-8e9b3d29c878","firstname":"Timothy","lastname":"Mutesasira","fcmid":"cGl8yIn4Tb-S36iYBtX_OS:APA91bHhn3xY5fkIqYPntLll4td7UFS2kDzgNbLaD8loEPW6V5Ik6OSpv10revAMb1ALJGXxwHKm9a-Ng7xF3npJPbhZjhVVNhxT2WhiJ7noEk4RTt5fMgE","username":"mutestimo72@gmail.com","email":"mutestimo72@gmail.com","gender":"Male","phone":"256781780862","mobile":"","issuperadmin":false,"isadmin":true,"isengineer":true,"isclerk":true,"iscitizen":true,"status":"1"},
{"userid":"82873d7a-1487-11f1-8e86-3251fadddc59","firstname":"WILBROAD ","lastname":"OFWONO ","fcmid":"","username":"wilbroado@gmail.com","email":"wilbroado@gmail.com","gender":"N/A","phone":"256788305149","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"ce36e212-16ca-11f1-8e86-3251fadddc59","firstname":"Kizito","lastname":"David","fcmid":"","username":"dkizito@kcca.go.ug","email":"dkizito@kcca.go.ug","gender":"N/A","phone":"256755701247","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"c1ffedec-0714-11f1-bcc9-86505373963a","firstname":"Grubex ","lastname":"Peter ","fcmid":"","username":"petergrubex@gmail.com","email":"petergrubex@gmail.com","gender":"N/A","phone":"256789912366","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"71742884-16dc-11f1-93db-1ed713bbbc93","firstname":"JB","lastname":"Achal","fcmid":"","username":"jba.achal@gmail.com","email":"jba.achal@gmail.com","gender":"N/A","phone":"256782059711","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"fabe4f1e-16de-11f1-8e86-3251fadddc59","firstname":"Monicah","lastname":"Nabwire ","fcmid":"","username":"mnabwire@kcca.go.ug","email":"mnabwire@kcca.go.ug","gender":"N/A","phone":"256782522421","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"4ae52b92-16e0-11f1-93db-1ed713bbbc93","firstname":"Ibrahim ","lastname":"Ogaram ","fcmid":"","username":"ibrahimogaram@gmail.com","email":"ibrahimogaram@gmail.com","gender":"N/A","phone":"256787363941","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"d0c695ca-16e0-11f1-93db-1ed713bbbc93","firstname":"Abraham ","lastname":"Kalanzi ","fcmid":"","username":"akalanzi@kcca.go.ug","email":"akalanzi@kcca.go.ug","gender":"N/A","phone":"256782559617","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"266a3aea-16e1-11f1-93db-1ed713bbbc93","firstname":"Daniel ","lastname":"NuweAbine ","fcmid":"","username":"mnuweabine@gmail.com","email":"mnuweabine@gmail.com","gender":"N/A","phone":"256701387600","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"34ffe7e4-001b-11f1-af4e-06c608bc5209","firstname":"Agnes","lastname":"Kahwa","fcmid":"","username":"agnes.kahwa@gmail.com","email":"agnes.kahwa@gmail.com","gender":"N/A","phone":"256782781754","mobile":"","issuperadmin":false,"isadmin":true,"isengineer":true,"isclerk":true,"iscitizen":true,"status":"1"},
{"userid":"b5064440-16de-11f1-93db-1ed713bbbc93","firstname":"Racheal ","lastname":"Kuliva ","fcmid":"","username":"rkuliva@kcca.go.ug","email":"rkuliva@kcca.go.ug","gender":"N/A","phone":"256774503452","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"4c934c80-196a-11f1-93db-1ed713bbbc93","firstname":"NADDEMEERA ","lastname":"SALIMAH ","fcmid":"","username":"salimahnaddemeera@gmail.com","email":"salimahnaddemeera@gmail.com","gender":"N/A","phone":"256778344545","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"},
{"userid":"b0c54ea4-1df9-11f1-8e86-3251fadddc59","firstname":"Kamoga","lastname":"Edwards","fcmid":"","username":"mimi123456256@gmail.com","email":"mimi123456256@gmail.com","gender":"N/A","phone":"256743995514","mobile":"","issuperadmin":false,"isadmin":false,"isengineer":false,"isclerk":false,"iscitizen":true,"status":"1"}
]
"""


def _normalize_phone(raw_phone: str | None, raw_mobile: str | None) -> str | None:
    p = (raw_phone or "").strip() or (raw_mobile or "").strip()
    if not p:
        return None
    if p.startswith("+"):
        return p
    if p.startswith("256"):
        return "+" + p
    return p


def _role_for_row(row: dict[str, Any]) -> str:
    email = (row.get("email") or "").strip().lower()
    if email == "superadmin@email.com":
        return "superadmin"
    return "citizen"


def upgrade() -> None:
    import bcrypt

    rows: list[dict[str, Any]] = json.loads(_LEGACY_USERS_JSON)
    pwd_hash = bcrypt.hashpw(
        MIGRATION_PLACEHOLDER_PASSWORD.encode("utf-8"),
        bcrypt.gensalt(rounds=12),
    ).decode("utf-8")

    insert_user = sa.text(
        """
        INSERT INTO users (
            id, email, phone, full_name, firstname, lastothernames,
            hashed_password, role_id, is_active, is_verified, fcm_token,
            datecreated, createdby, dateupdated, updatedby
        ) VALUES (
            :id, :email, :phone, :full_name, :firstname, :lastothernames,
            :hashed_password, :role_id, true, true, :fcm_token,
            NOW(), 'alembic_031', NOW(), 'alembic_031'
        )
        ON CONFLICT (email) DO UPDATE SET
            phone = EXCLUDED.phone,
            full_name = EXCLUDED.full_name,
            firstname = EXCLUDED.firstname,
            lastothernames = EXCLUDED.lastothernames,
            hashed_password = EXCLUDED.hashed_password,
            role_id = EXCLUDED.role_id,
            is_active = EXCLUDED.is_active,
            is_verified = EXCLUDED.is_verified,
            fcm_token = EXCLUDED.fcm_token,
            dateupdated = NOW(),
            updatedby = 'alembic_031'
        RETURNING id
        """
    )

    upsert_role = sa.text(
        """
        INSERT INTO user_roles (id, user_id, role_id, datecreated, createdby, dateupdated, updatedby)
        VALUES (:id, :user_id, :role_id, NOW(), 'alembic_031', NOW(), 'alembic_031')
        ON CONFLICT (user_id) DO UPDATE SET
            role_id = EXCLUDED.role_id,
            dateupdated = NOW(),
            updatedby = 'alembic_031',
            datedeleted = NULL
        """
    )

    conn = op.get_bind()
    for row in rows:
        uid = str(row["userid"]).strip()
        email = (row.get("email") or "").strip().lower()
        fn = (row.get("firstname") or "").strip()
        ln = (row.get("lastname") or "").strip()
        full_name = (fn + " " + ln).strip() or None
        phone = _normalize_phone(row.get("phone"), row.get("mobile"))
        fcm = (row.get("fcmid") or "").strip() or None
        if fcm and len(fcm) > 2000:
            fcm = fcm[:2000]
        role_id = _role_for_row(row)

        user_id = conn.execute(
            insert_user,
            {
                "id": uid,
                "email": email,
                "phone": phone,
                "full_name": full_name,
                "firstname": fn or None,
                "lastothernames": ln or None,
                "hashed_password": pwd_hash,
                "role_id": role_id,
                "fcm_token": fcm,
            },
        ).scalar()
        resolved_user_id = str(user_id) if user_id else uid
        conn.execute(
            upsert_role,
            {
                "id": str(uuid.uuid4()),
                "user_id": resolved_user_id,
                "role_id": role_id,
            },
        )


def downgrade() -> None:
    rows: list[dict[str, Any]] = json.loads(_LEGACY_USERS_JSON)
    ids = [str(r["userid"]) for r in rows]
    conn = op.get_bind()
    for uid in ids:
        conn.execute(sa.text("DELETE FROM user_roles WHERE user_id = :uid"), {"uid": uid})
        conn.execute(sa.text("DELETE FROM users WHERE id = :uid"), {"uid": uid})
