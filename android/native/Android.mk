BASE_LF := $(call my-dir)
include $(BASE_LF)/../build/hev/Android.mk
LOCAL_PATH := $(BASE_LF)
include $(CLEAR_VARS)
LOCAL_MODULE := lf-kcp
LOCAL_SRC_FILES := bridge.c ../build/kcp/ikcp.c
LOCAL_C_INCLUDES := $(LOCAL_PATH)/../build/kcp
LOCAL_LDFLAGS := -Wl,-z,max-page-size=16384
include $(BUILD_SHARED_LIBRARY)
