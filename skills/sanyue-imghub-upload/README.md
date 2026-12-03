# sanyue-imghub-upload

把文件传到自建的 **Sanyue ImgHub / CloudFlare-ImgBed** 图床，小文件单请求、大文件自动分块，传完可回验 SHA256，附带后台容量/目录/删除操作。

## 安装

```bash
./scripts/install.sh sanyue-imghub-upload
# 或上传 dist/sanyue-imghub-upload.zip 到 WorkBuddy「添加技能」
```

## 配置

```bash
cp config.example.json assets/config.json
```

```json
{
  "base_url": "https://img.example.com",
  "auth_code": "上传密码",
  "admin_user": "后台用户名",
  "admin_password": "后台密码"
}
```

也支持环境变量 `SANYUE_BASE_URL` / `SANYUE_AUTH_CODE` / `SANYUE_ADMIN_USER` / `SANYUE_ADMIN_PASSWORD`。

## 用法

```bash
python scripts/sanyue_upload.py upload --file app.apk --folder software
python scripts/sanyue_upload.py upload --file ffmpeg.zip --folder software   # >20MB 自动分块
python scripts/sanyue_upload.py verify --url https://img.example.com/file/software/xxx.zip --file ffmpeg.zip
python scripts/sanyue_upload.py quota
python scripts/sanyue_upload.py browse
python scripts/sanyue_upload.py delete --path software/xxx.zip
```

## 两个必须知道的坑

1. 上传鉴权只认请求头 `authCode`，`Authorization` 一定 401。
2. 分块上传的 `uploadChannel` 必须写 `telegram`/`cfr2`/`s3`/`discord`；写 `default` 会导致合并阶段 `500 Only 0/N chunks completed successfully`。脚本会自动读 `/api/channels` 推断。

详细协议见 [`references/api.md`](references/api.md)。
