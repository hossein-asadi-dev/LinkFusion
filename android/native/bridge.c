#include <jni.h>
#include <stdint.h>
#include <stdlib.h>
#include "ikcp.h"
#define API(n) Java_io_linkfusion_Kcp_##n
#define K ((ikcpcb *)(intptr_t)handle)

// All calls, including the synchronous output callback, run on the mux thread.
typedef struct { JNIEnv *env; jobject owner; jmethodID emit; } Context;
static int output(const char *data, int n, ikcpcb *k, void *u) {
    Context *ctx = u;
    JNIEnv *env = ctx->env;
    if ((*env)->ExceptionCheck(env)) return -1;
    jbyteArray buf = (*env)->NewByteArray(env, n);
    if (!buf) return -1;
    (*env)->SetByteArrayRegion(env, buf, 0, n, (const jbyte*)data);
    (*env)->CallVoidMethod(env, ctx->owner, ctx->emit, buf);
    (*env)->DeleteLocalRef(env, buf);
    return 0;
}
JNIEXPORT jlong JNICALL API(create)(JNIEnv *e, jobject obj, jint id) {
    Context *ctx = calloc(1,sizeof(Context));
    if (!ctx) return 0;
    ctx->emit = (*e)->GetMethodID(e, (*e)->GetObjectClass(e,obj),"emit","([B)V");
    ikcpcb *k = ikcp_create(id,ctx);
    if (!k || !ctx->emit) { if(k) ikcp_release(k); free(ctx); return 0; }
    ikcp_setmtu(k,1150);
    ikcp_wndsize(k,384,768);
    ikcp_nodelay(k,1,10,2,1);
    ikcp_setoutput(k,output);
    return (intptr_t)k;
}
JNIEXPORT void JNICALL API(update)(JNIEnv *e,jobject o,jlong handle,jint now) {
    Context *ctx=K->user; ctx->env=e; ctx->owner=o;
    ikcp_update(K,(IUINT32)now);
    ctx->owner=NULL; ctx->env=NULL;
}
JNIEXPORT jint JNICALL API(push)(JNIEnv *e,jobject o,jlong handle,jbyteArray data,jboolean incoming) {
    int len=(*e)->GetArrayLength(e,data);
    jbyte *buf=(*e)->GetByteArrayElements(e,data,NULL);
    if(!buf) return -1;
    int result=incoming?ikcp_input(K,(char*)buf,len):ikcp_send(K,(char*)buf,len);
    (*e)->ReleaseByteArrayElements(e,data,buf,JNI_ABORT);
    return result;
}
JNIEXPORT jbyteArray JNICALL API(read)(JNIEnv *e,jobject o,jlong handle) {
    int n=ikcp_peeksize(K);
    if(n<=0 || n>131072) return NULL;
    jbyteArray data=(*e)->NewByteArray(e,n);
    if(!data) return NULL;
    jbyte *buf=(*e)->GetByteArrayElements(e,data,NULL);
    if(!buf) return NULL;
    ikcp_recv(K,(char*)buf,n);
    (*e)->ReleaseByteArrayElements(e,data,buf,0);
    return data;
}
JNIEXPORT jint JNICALL API(backlog)(JNIEnv *e,jobject o,jlong handle) { return ikcp_waitsnd(K); }
JNIEXPORT void JNICALL API(destroy)(JNIEnv *e,jobject o,jlong handle) {
    free(K->user); ikcp_release(K);
}
