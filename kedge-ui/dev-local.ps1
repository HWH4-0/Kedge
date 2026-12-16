$env:NEXT_TEST_WASM = "1"
$env:NEXT_TEST_WASM_DIR = Join-Path $PSScriptRoot "node_modules\@next\swc-wasm-nodejs"
npm run dev
