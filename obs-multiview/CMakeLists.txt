cmake_minimum_required(VERSION 3.28)
project(soundlive-ndi-multiview VERSION 0.4.12 LANGUAGES CXX)

option(SOUNDLIVE_MULTIVIEW_TEST_ONLY "Build only SDK-independent logic tests" OFF)
include(CTest)
if(BUILD_TESTING)
    add_executable(multiview-tests tests/layout_test.cpp)
    target_compile_features(multiview-tests PRIVATE cxx_std_17)
    target_include_directories(multiview-tests PRIVATE src)
    add_test(NAME multiview-logic COMMAND multiview-tests)
    add_executable(replay-ring-tests tests/replay_ring_test.cpp)
    target_compile_features(replay-ring-tests PRIVATE cxx_std_17)
    target_include_directories(replay-ring-tests PRIVATE src)
    add_test(NAME replay-ring COMMAND replay-ring-tests)
    add_executable(replay-preview-tests tests/replay_preview_test.cpp)
    target_compile_features(replay-preview-tests PRIVATE cxx_std_17)
    target_include_directories(replay-preview-tests PRIVATE src)
    add_test(NAME replay-preview COMMAND replay-preview-tests)
    add_executable(replay-scrub-tests tests/replay_scrub_test.cpp)
    target_compile_features(replay-scrub-tests PRIVATE cxx_std_17)
    target_include_directories(replay-scrub-tests PRIVATE src)
    add_test(NAME replay-scrub COMMAND replay-scrub-tests)
endif()
if(SOUNDLIVE_MULTIVIEW_TEST_ONLY)
    return()
endif()

set(SOUNDLIVE_OBS_MAJOR "32" CACHE STRING "Major OBS SDK version (32 or 33)")
if(NOT SOUNDLIVE_OBS_MAJOR MATCHES "^(32|33)$")
    message(FATAL_ERROR "The multiview supports OBS SDK 32 or 33.")
endif()
find_package(libobs ${SOUNDLIVE_OBS_MAJOR} CONFIG REQUIRED)
find_package(obs-frontend-api ${SOUNDLIVE_OBS_MAJOR} CONFIG REQUIRED)
find_package(Qt6 6.2 CONFIG REQUIRED COMPONENTS Core Gui Widgets Network)
find_package(Threads REQUIRED)
if(BUILD_TESTING AND NOT WIN32)
    add_executable(remote-server-tests tests/remote_server_test.cpp)
    target_compile_features(remote-server-tests PRIVATE cxx_std_17)
    target_include_directories(remote-server-tests PRIVATE src)
    target_link_libraries(remote-server-tests PRIVATE Qt6::Core Qt6::Gui Qt6::Network Threads::Threads)
    add_test(NAME remote-server COMMAND remote-server-tests)
    set_tests_properties(remote-server PROPERTIES TIMEOUT 20)
endif()

set(NDI_SDK_INCLUDE_DIR "" CACHE PATH "Directory containing Processing.NDI.Lib.h")
if(NOT NDI_SDK_INCLUDE_DIR)
    find_path(NDI_HEADERS_PATH NAMES Processing.NDI.Lib.h
        HINTS "$ENV{NDI_SDK_DIR}/Include" "$ENV{NDI_SDK_DIR}/include"
              "$ENV{NDI_SDK_DIR}" "C:/Program Files/NDI/NDI 6 SDK/Include"
              "/usr/local/include" "/opt/ndi-sdk/include")
    set(NDI_SDK_INCLUDE_DIR "${NDI_HEADERS_PATH}")
endif()
if(NOT EXISTS "${NDI_SDK_INCLUDE_DIR}/Processing.NDI.DynamicLoad.h")
    message(FATAL_ERROR "NDI 6 SDK headers required. Set -DNDI_SDK_INCLUDE_DIR=<SDK include directory>.")
endif()

add_library(soundlive-ndi-multiview MODULE src/plugin.cpp src/receiver.cpp src/replay_track.cpp src/replay_output.cpp)
target_compile_features(soundlive-ndi-multiview PRIVATE cxx_std_17)
target_include_directories(soundlive-ndi-multiview PRIVATE "${NDI_SDK_INCLUDE_DIR}")
target_link_libraries(soundlive-ndi-multiview PRIVATE
    OBS::libobs Qt6::Core Qt6::Gui Qt6::Widgets Qt6::Network Threads::Threads)

if(TARGET OBS::obs-frontend-api)
    target_link_libraries(soundlive-ndi-multiview PRIVATE OBS::obs-frontend-api)
elseif(TARGET OBS::frontend-api)
    target_link_libraries(soundlive-ndi-multiview PRIVATE OBS::frontend-api)
else()
    message(FATAL_ERROR "The OBS frontend API development target is missing.")
endif()

set_target_properties(soundlive-ndi-multiview PROPERTIES PREFIX "")
if(WIN32)
    target_compile_definitions(soundlive-ndi-multiview PRIVATE NOMINMAX WIN32_LEAN_AND_MEAN)
endif()
if(MSVC)
    target_compile_options(soundlive-ndi-multiview PRIVATE /utf-8 /permissive-)
endif()

# A portable directory layout accepted by the OBS 32 plugin loader.
install(TARGETS soundlive-ndi-multiview
    RUNTIME DESTINATION soundlive-ndi-multiview/bin/64bit
    LIBRARY DESTINATION soundlive-ndi-multiview/bin/64bit)
install(FILES README.md DESTINATION soundlive-ndi-multiview/data)



install(FILES assets/GO-Replay-1080p60.webm assets/JET-7M-1080p60.webm DESTINATION soundlive-ndi-multiview/data)
