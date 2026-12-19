cmake_minimum_required(VERSION 3.18)
project(soundlive_camera LANGUAGES CXX)
if(NOT EXISTS "${NDI_INCLUDE_DIR}/Processing.NDI.Lib.h" OR NOT EXISTS "${NDI_LIBRARY}")
  message(FATAL_ERROR "Provide NDI_INCLUDE_DIR and NDI_LIBRARY for the target platform")
endif()
add_library(soundlive_camera STATIC sender.cpp scoreboard.cpp)
target_compile_features(soundlive_camera PUBLIC cxx_std_17)
set_target_properties(soundlive_camera PROPERTIES POSITION_INDEPENDENT_CODE ON)
target_include_directories(soundlive_camera PRIVATE "${NDI_INCLUDE_DIR}")
target_link_libraries(soundlive_camera PUBLIC "${NDI_LIBRARY}")

# SDK documentation and installed headers use different spellings in some
# releases. Check the real header AND library for the v2 async entry point.
# If absent, Android's latest-frame worker still performs synchronous sends
# independently of CameraX; iOS remains on its original synchronous path.
if(ANDROID)
  include(CheckCXXSourceCompiles)
  include(CMakePushCheckState)
  cmake_push_check_state(RESET)
  set(CMAKE_REQUIRED_INCLUDES "${NDI_INCLUDE_DIR}")
  set(CMAKE_REQUIRED_LIBRARIES "${NDI_LIBRARY}")
  check_cxx_source_compiles("#include <Processing.NDI.Lib.h>
int main() { NDIlib_send_send_video_async_v2(nullptr, nullptr); return 0; }" SL_NDI_HAS_ASYNC_VIDEO_V2)
  cmake_pop_check_state()
  if(SL_NDI_HAS_ASYNC_VIDEO_V2)
    target_compile_definitions(soundlive_camera PRIVATE SL_NDI_HAS_ASYNC_VIDEO_V2=1)
    message(STATUS "SoundLive Android: NDI v2 asynchronous video enabled")
  else()
    message(STATUS "SoundLive Android: NDI SDK without v2 async API, using synchronous SDK calls on the dedicated sender thread")
  endif()
endif()
