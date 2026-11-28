"""仅创建 M3 独立命名空间及最小角色，不触碰原平台对象或权限。"""

M3_BOOTSTRAP_DDL = r"""
DO $owner$
BEGIN
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='dayu_published_brief_ack_owner') THEN
  CREATE ROLE dayu_published_brief_ack_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
   NOREPLICATION NOBYPASSRLS;
 END IF;
 IF NOT EXISTS(SELECT FROM pg_roles r WHERE r.rolname='dayu_published_brief_ack_owner'
   AND NOT(r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
   AND NOT EXISTS(SELECT FROM pg_auth_members m WHERE r.oid IN(m.member,m.roleid)))
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='M3_OWNER_AUTHORITY_MISMATCH'; END IF;
END;
$owner$;
CREATE ROLE dayu_human_session_verifier LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE SCHEMA dayu_human_session_v1 AUTHORIZATION dayu_published_brief_ack_owner;
REVOKE ALL ON SCHEMA dayu_human_session_v1 FROM PUBLIC;
GRANT USAGE ON SCHEMA dayu_human_session_v1 TO dayu_human_session_verifier,dayu_platform_app;
"""
