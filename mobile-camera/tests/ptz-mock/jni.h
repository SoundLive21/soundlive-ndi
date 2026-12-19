#pragma once
#include <cstdint>
using jint=int;using jlong=int64_t;using jboolean=bool;using jobject=void*;using jclass=void*;using jstring=const char*;using jlongArray=void*;using jintArray=void*;
#define JNIEXPORT
#define JNICALL
struct JNIEnv {
 const char* GetStringUTFChars(jstring s,void*){return s;}void ReleaseStringUTFChars(jstring,const char*){}
 jlongArray NewLongArray(int){return nullptr;}void SetLongArrayRegion(jlongArray,int,int,const jlong*){}
 jintArray NewIntArray(int){return nullptr;}void SetIntArrayRegion(jintArray,int,int,const jint*){}
};
