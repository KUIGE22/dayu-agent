"""新 schema 的独立复合类型规范目录；作为 schema DDL 子组件精确封存，不放行任意类型。"""

from sqlalchemy import text

COMPOSITE_TYPES_SQL = """COALESCE((SELECT jsonb_agg(jsonb_build_object(
 'name',ct.typname,'owner',pg_catalog.pg_get_userbyid(ct.typowner),
 'kind',ct.typtype,'category',ct.typcategory,'defined',ct.typisdefined,'preferred',ct.typispreferred,
 'length',ct.typlen,'by_value',ct.typbyval,'delimiter',ct.typdelim,'alignment',ct.typalign,
 'storage',ct.typstorage,'not_null',ct.typnotnull,'dimensions',ct.typndims,
 'input',ct.typinput::regprocedure::text,'output',ct.typoutput::regprocedure::text,
 'receive',NULLIF(ct.typreceive,0::oid)::regprocedure::text,
 'send',NULLIF(ct.typsend,0::oid)::regprocedure::text,
 'typmod_in',NULLIF(ct.typmodin,0::oid)::regprocedure::text,
 'typmod_out',NULLIF(ct.typmodout,0::oid)::regprocedure::text,
 'analyze',NULLIF(ct.typanalyze,0::oid)::regprocedure::text,
 'subscript',NULLIF(ct.typsubscript,0::oid)::regprocedure::text,
 'default',ct.typdefault,'default_expression',pg_catalog.pg_get_expr(ct.typdefaultbin,0),
 'acl',{type_acl},
 'relation',jsonb_build_object('name',cc.relname,'owner',pg_catalog.pg_get_userbyid(cc.relowner),
   'schema',cn.nspname,'kind',cc.relkind,'persistence',cc.relpersistence,'options',cc.reloptions),
 'attributes',COALESCE((SELECT jsonb_agg(jsonb_build_object(
   'ordinal',ca.attnum,'name',ca.attname,'type',pg_catalog.format_type(ca.atttypid,ca.atttypmod),
   'not_null',ca.attnotnull,'dropped',ca.attisdropped,'identity',ca.attidentity,'generated',ca.attgenerated,
   'default',pg_catalog.pg_get_expr(cd.adbin,cd.adrelid),'storage',ca.attstorage,'compression',ca.attcompression,
   'statistics',ca.attstattarget,'options',ca.attoptions,'local',ca.attislocal,'inheritance_count',ca.attinhcount,
   'has_missing',ca.atthasmissing,'collation',can.nspname||'.'||cac.collname,'acl',{attribute_acl})
   ORDER BY ca.attnum) FROM pg_catalog.pg_attribute ca
   LEFT JOIN pg_catalog.pg_attrdef cd ON cd.adrelid=ca.attrelid AND cd.adnum=ca.attnum
   LEFT JOIN pg_catalog.pg_collation cac ON cac.oid=ca.attcollation
   LEFT JOIN pg_catalog.pg_namespace can ON can.oid=cac.collnamespace
   WHERE ca.attrelid=cc.oid AND ca.attnum>0),'[]'::jsonb),
 'array',jsonb_build_object('name',at.typname,'schema',an.nspname,'owner',pg_catalog.pg_get_userbyid(at.typowner),
   'kind',at.typtype,'category',at.typcategory,'defined',at.typisdefined,'preferred',at.typispreferred,
   'length',at.typlen,'by_value',at.typbyval,'delimiter',at.typdelim,'alignment',at.typalign,'storage',at.typstorage,
   'not_null',at.typnotnull,'dimensions',at.typndims,'element',pg_catalog.format_type(at.typelem,NULL),
   'input',at.typinput::regprocedure::text,'output',at.typoutput::regprocedure::text,
   'receive',NULLIF(at.typreceive,0::oid)::regprocedure::text,'send',NULLIF(at.typsend,0::oid)::regprocedure::text,
   'typmod_in',NULLIF(at.typmodin,0::oid)::regprocedure::text,'typmod_out',NULLIF(at.typmodout,0::oid)::regprocedure::text,
   'analyze',NULLIF(at.typanalyze,0::oid)::regprocedure::text,'subscript',NULLIF(at.typsubscript,0::oid)::regprocedure::text,
   'default',at.typdefault,'default_expression',pg_catalog.pg_get_expr(at.typdefaultbin,0),'acl',{array_acl})
 ) ORDER BY ct.typname COLLATE "C")
 FROM pg_catalog.pg_type ct JOIN pg_catalog.pg_class cc ON cc.oid=ct.typrelid AND cc.relkind='c'
 JOIN pg_catalog.pg_namespace cn ON cn.oid=cc.relnamespace
 LEFT JOIN pg_catalog.pg_type at ON at.oid=ct.typarray
 LEFT JOIN pg_catalog.pg_namespace an ON an.oid=at.typnamespace
 WHERE ct.typnamespace=n.oid),'[]'::jsonb)"""

COMPOSITE_TYPE_MEMBERS = text("""WITH composites AS (
 SELECT t.oid,t.typrelid,t.typarray FROM pg_type t JOIN pg_class c ON c.oid=t.typrelid
 WHERE t.typnamespace=:namespace AND c.relkind='c'
)
 SELECT 'pg_class'::regclass::bigint,typrelid::bigint,0 FROM composites
 UNION ALL SELECT 'pg_type'::regclass::bigint,oid::bigint,0 FROM composites
 UNION ALL SELECT 'pg_type'::regclass::bigint,typarray::bigint,0 FROM composites WHERE typarray<>0
 UNION ALL SELECT 'pg_class'::regclass::bigint,a.attrelid::bigint,a.attnum::int
 FROM composites c JOIN pg_attribute a ON a.attrelid=c.typrelid WHERE a.attnum>0 AND NOT a.attisdropped
""")
