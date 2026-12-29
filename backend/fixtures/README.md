# 受控企业数据

导入器把从受控原始资料中读出的企业事实（厂址、知识库条目、扫描件登记）放在代码之外，
避免这些事实随公开仓库一起发布。

## 用法

1. 把 `enterprise-data.template.json` 复制到
   `source-materials/data/_extracted/enterprise-data.json`。
2. 按受控原件填写三个数组：
   - `sites`：厂址名称、完整地址与角色。
   - `knowledge`：知识条目，字段为 `slug`、`title`、`category`、`codes`、`body`、`refs`。
     `refs` 写明依据来源，便于日后追溯。
   - `iso_certificates`：无文字层的扫描件登记，字段为 `title`、`document_number`、`issuer`、
     `standard`、`pages`、`valid_from`、`valid_to`、`site`、`product_codes`、`scope`、
     `limitations`、`scope_detail`。
3. 运行 `python manage.py import_materials`。文件缺失时导入器不会中断，
   只会在命令行提示"未找到受控企业数据文件，知识库与厂址为空"。

`source-materials/` 整个目录已在 `.gitignore` 内，登记内容不会进入版本控制。
