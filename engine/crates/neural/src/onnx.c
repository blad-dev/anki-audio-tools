/* The few calls of onnxruntime's C API that onnx.rs needs: one CPU thread, one float input and output of one shape. */

#include <stddef.h>
#include <stdint.h>

#include "onnxruntime_c_api.h"

static const OrtApi *api(void) { return OrtGetApiBase()->GetApi(ORT_API_VERSION); }

/* 1 if it went well */
static int ok(OrtStatus *status) {
  if (status == NULL) return 1;
  api()->ReleaseStatus(status);
  return 0;
}

/* The runtime keeps one environment for the process, so another is only another reference to it. */
int snappy_onnx_load(const void *model, size_t size, OrtEnv **env, OrtSession **session) {
  OrtSessionOptions *options = NULL;
  int loaded = ok(api()->CreateEnv(ORT_LOGGING_LEVEL_ERROR, "snappy", env)) &&
               ok(api()->CreateSessionOptions(&options)) && ok(api()->SetIntraOpNumThreads(options, 1)) &&
               ok(api()->SetInterOpNumThreads(options, 1)) && ok(api()->DisableCpuMemArena(options)) &&
               ok(api()->CreateSessionFromArray(*env, model, size, options, session));
  api()->ReleaseSessionOptions(options);
  return loaded;
}

void snappy_onnx_free(OrtEnv *env, OrtSession *session) {
  api()->ReleaseSession(session);
  api()->ReleaseEnv(env);
}

OrtRunOptions *snappy_onnx_new_run(void) {
  OrtRunOptions *run = NULL;
  ok(api()->CreateRunOptions(&run));
  return run;
}

/* From any thread: the runs with it end soon, and fail. */
void snappy_onnx_stop(OrtRunOptions *run) { ok(api()->RunOptionsSetTerminate(run)); }

void snappy_onnx_free_run(OrtRunOptions *run) { api()->ReleaseRunOptions(run); }

int snappy_onnx_run(OrtSession *session, OrtRunOptions *run, const char *input_name, const char *output_name,
                    float *input, float *output, size_t count, const int64_t *shape, size_t dimensions) {
  OrtMemoryInfo *memory = NULL;
  OrtValue *in = NULL, *out = NULL;
  const size_t bytes = count * sizeof(float);
  const ONNXTensorElementDataType type = ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT;
  int ran = ok(api()->CreateCpuMemoryInfo(OrtDeviceAllocator, OrtMemTypeDefault, &memory)) &&
            ok(api()->CreateTensorWithDataAsOrtValue(memory, input, bytes, shape, dimensions, type, &in)) &&
            ok(api()->CreateTensorWithDataAsOrtValue(memory, output, bytes, shape, dimensions, type, &out)) &&
            ok(api()->Run(session, run, &input_name, (const OrtValue *const *)&in, 1, &output_name, 1, &out));
  api()->ReleaseValue(in);
  api()->ReleaseValue(out);
  api()->ReleaseMemoryInfo(memory);
  return ran;
}
