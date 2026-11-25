$tok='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'
foreach ($n in @('D_robustness_scores.zip','D_test_submissions.zip')) {
  $f = 'C:\桌面\final project\LaDe\' + $n
  curl.exe -sS -X POST -H "Authorization: token $tok" -H "Content-Type: application/zip" --data-binary "@$f" "https://uploads.github.com/repos/lydia060115/ML-Project/releases/457721508/assets?name=$n" 2>&1 | Out-File -FilePath (Join-Path 'C:\Users\17322\AppData\Local\Temp\d_push' ($n + '.resp.json')) -Encoding utf8
  "done $n" | Out-File -FilePath (Join-Path 'C:\Users\17322\AppData\Local\Temp\d_push' 'upload.log') -Append -Encoding utf8
}
