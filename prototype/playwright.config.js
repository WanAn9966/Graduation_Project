const env=process.env

export default {
  origin:env.ZHIXU_E2E_ORIGIN,
  password:env.ZHIXU_E2E_PASSWORD,
  launch:{executablePath:env.CHROME_PATH},
  traceDir:env.ZHIXU_E2E_TRACE_DIR,
  context:{viewport:{width:1440,height:1000}},
  actionTimeout:10_000,
  testTimeout:120_000
}
