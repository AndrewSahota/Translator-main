# API Connectivity Test Plan

## Overview
Create a simple test script to verify OpenAI API connectivity without performing actual translation work.

## Test Requirements

### 1. Basic Configuration Test
- Load settings from `.env` file
- Verify OpenAI API key is present and not empty
- Display configured model name and settings

### 2. API Authentication Test
- Create OpenAI client with configured API key
- Make a minimal API call to verify authentication
- Use a simple, low-cost request (like a basic completion)

### 3. Model Access Test
- Verify the configured model (`gpt-5`) is accessible
- Test if the model responds to requests
- Handle model availability issues gracefully

### 4. Rate Limiter Health Check
- Initialize rate limiter components
- Check if circuit breaker is healthy
- Display rate limiting configuration

## Implementation Details

### Script Structure
```
test_api_connectivity.py
├── Load configuration
├── Test 1: Configuration validation
├── Test 2: API authentication
├── Test 3: Model accessibility  
├── Test 4: Rate limiter health
└── Summary report
```

### Test Cases

#### Test 1: Configuration Validation
- Load `TranslationSettings` from environment
- Verify `OPENAI_API_KEY` is present and valid format
- Display key model and rate limiting settings
- **Expected Result**: Configuration loaded successfully

#### Test 2: API Authentication
- Create OpenAI client with API key
- Make minimal API call (e.g., simple completion with 1 token max)
- Test request: "ping" → expect any response
- **Expected Result**: 200 response with valid structure

#### Test 3: Model Accessibility
- Test specific model configured in settings (`gpt-5`)
- Make simple request to verify model is accessible
- Handle model not found or access denied errors
- **Expected Result**: Model responds without authentication errors

#### Test 4: Rate Limiter Health Check
- Initialize `RateLimitManager` with settings
- Check circuit breaker state
- Verify token bucket initialization
- **Expected Result**: Rate limiter is healthy and ready

### Error Handling Strategy
- Catch and report specific OpenAI API errors
- Distinguish between authentication, authorization, and availability issues
- Provide clear feedback on what's working vs. what needs attention
- Exit codes: 0 = success, 1 = configuration issues, 2 = API issues

### Sample Output Format
```
🔧 API Connectivity Test
========================

✓ Configuration loaded successfully
  - OpenAI API Key: sk-proj-****...***A (valid format)
  - Model: gpt-5
  - Rate limit: 40000 tokens/min, 500 requests/min

✓ API Authentication successful  
  - Connected to OpenAI API
  - Response time: 245ms

✓ Model Access verified
  - Model 'gpt-5' is accessible
  - Test completion successful

✓ Rate Limiter healthy
  - Circuit breaker: CLOSED (healthy)
  - Token bucket initialized
  - Queue ready (0/1000)

🎉 All tests passed! API is ready for translation work.
```

## Next Steps
1. Switch to Code mode to implement the test script
2. Run the test to verify current setup
3. Address any issues found during testing
4. Document results and recommendations