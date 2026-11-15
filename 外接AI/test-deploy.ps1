# Deploy (deploy.com) 连通性 / 鉴权 / 余额 一次性排查脚本
# 用法：
#   $env:DEPLOY_API_KEY = "你的 Secret Key"     # 只放在环境变量里，别写进文件
#   .\test-deploy.ps1
#   .\test-deploy.ps1 -BaseUrl https://api-cdn.deploy.com/api/v1   # 国内线路试试这个

param(
    [string]$BaseUrl = "https://api.deploy.com/api/v1",
    [string]$Model   = "deepseek-ai/deepseek-v4.1-flash-1017"
)

$ErrorActionPreference = "Continue"
$BaseUrl = $BaseUrl.TrimEnd("/")

function Show-Step($n, $text) { Write-Host "`n[$n] $text" -ForegroundColor Cyan }

# ---------- 1. 域名可达性（不需要密钥） ----------
Show-Step 1 "探测 $BaseUrl/models （不带密钥，只验证域名和路径对不对）"
try {
    $r = Invoke-WebRequest -Uri "$BaseUrl/models" -Method GET -SkipHttpErrorCheck -TimeoutSec 20
    if ($r.StatusCode -eq 200) {
        $models = ($r.Content | ConvertFrom-Json).data
        Write-Host "  OK 200，可用模型：" -ForegroundColor Green
        $models | ForEach-Object { Write-Host "    - $($_.id)" }
        if ($models.id -notcontains $Model) {
            Write-Host "  ! 你配置的模型 '$Model' 不在列表里，肯定报 400 Invalid payload / model not found" -ForegroundColor Yellow
        }
    }
    elseif ($r.StatusCode -eq 404) {
        Write-Host "  404：Base URL 路径错了。正确形式是 https://api.deploy.com/api/v1 （结尾不要多余 /chat/completions）" -ForegroundColor Red
    }
    else {
        Write-Host "  返回 $($r.StatusCode)：$($r.Content)" -ForegroundColor Yellow
    }
}
catch {
    Write-Host "  连不上：$($_.Exception.Message)" -ForegroundColor Red
    Write-Host "  → 先试 https://api-cdn.deploy.com/api/v1 ，再试 https://api-sf1.deploy.com/api/v1 / https://api-va1.deploy.com/api/v1" -ForegroundColor Yellow
}

# ---------- 2. 密钥 + 模型 + 余额（POST 真实调用） ----------
Show-Step 2 "POST $BaseUrl/chat/completions （验证密钥、模型、组织余额）"
$key = $env:DEPLOY_API_KEY
if ([string]::IsNullOrWhiteSpace($key)) {
    Write-Host "  跳过：没设置 DEPLOY_API_KEY 环境变量" -ForegroundColor Yellow
    exit 1
}
$key = $key.Trim().Trim('"').Trim("'")
Write-Host ("  密钥长度 {0}，前 6 位 {1}…" -f $key.Length, $key.Substring(0, [Math]::Min(6, $key.Length)))

$body = @{
    model    = $Model
    messages = @(@{ role = "user"; content = "Reply with the single word: connected" })
} | ConvertTo-Json -Depth 5

try {
    $resp = Invoke-WebRequest -Uri "$BaseUrl/chat/completions" -Method POST `
        -Headers @{ Authorization = "Bearer $key"; "Content-Type" = "application/json" } `
        -Body $body -SkipHttpErrorCheck -TimeoutSec 90

    $code = $resp.StatusCode
    Write-Host "  HTTP $code" -ForegroundColor $(if ($code -eq 200) { "Green" } else { "Red" })
    if ($code -eq 200) {
        $j = $resp.Content | ConvertFrom-Json
        Write-Host "  模型回包：$($j.model)" -ForegroundColor Green
        Write-Host "  内容：$($j.choices[0].message.content)"
        Write-Host "  usage：prompt=$($j.usage.prompt_tokens) completion=$($j.usage.completion_tokens)" -ForegroundColor Green
        Write-Host "`n  结论：密钥、模型、余额全部正常，问题在调用方（Base URL 拼接 / 请求体格式 / 超时）。" -ForegroundColor Green
    }
    else {
        $msg = $resp.Content
        Write-Host "  响应体：$msg"
        switch ($code) {
            401 { Write-Host "  → 401 Invalid or expired token：密钥本身不对。最常见是用成了控制台里的 Access Key ID，而 API 要的是 Secret Key（只在创建时显示一次）。也可能密钥被删/带空格引号。" -ForegroundColor Yellow }
            403 { Write-Host "  → 403：密钥有效但无权用这个模型/组织，去 portal.deploy.com 看 API Keys 和模型授权。" -ForegroundColor Yellow }
            404 { Write-Host "  → 404：路径拼错。不要写成 /api/v1/v1/chat/completions 或 https://deploy.com/..." -ForegroundColor Yellow }
            405 { Write-Host "  → 405：Deploy 用 405 表示组织暂停（余额不足/未充值）。去 portal.deploy.com 充值，或发邮件 support@deploy.com。" -ForegroundColor Yellow }
            400 { Write-Host "  → 400 Invalid payload：模型 ID 必须是命名空间全名 deepseek-ai/deepseek-v4.1-flash-1017 或 zai-org/glm-5.3-flash。" -ForegroundColor Yellow }
            429 { Write-Host "  → 429：默认 5 req/s 限流。" -ForegroundColor Yellow }
            default { Write-Host "  → 未知状态码，把响应体存下来对照 https://docs.deploy.com/errors-and-limits" -ForegroundColor Yellow }
        }
    }
}
catch {
    Write-Host "  请求异常：$($_.Exception.Message)" -ForegroundColor Red
}
