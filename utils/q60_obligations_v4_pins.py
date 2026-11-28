"""Q60 v4 独立信任根：固定生成器和交付报告身份，避免生成器自含自身摘要的循环。"""

GENERATOR_PIN: tuple[int, str] = (41600, '6b5355207b5cb1beb0763c2ce49e37415d9bcdf1ad7058608d2b8c2c2ae458d1')
REPORT_SHA256 = "19b86d725d994bb02e8234c4f73d9cf529f13d69e6140ae8f66240e816f7338a"
