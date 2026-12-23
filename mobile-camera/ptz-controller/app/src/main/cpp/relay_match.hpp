#pragma once
#include <string>
namespace sl {
inline std::string sourceShort(const std::string &name){
    auto start=name.find(" (");
    return start!=std::string::npos&&!name.empty()&&name.back()==')'?name.substr(start+2,name.size()-start-3):name;
}
// Return 2 for exact original identity, 1 for an unambiguous short-name
// match. Never accept any original camera as a relay or guess an empty name.
inline int relayMatch(const std::string& candidate,const std::string& requested){
    constexpr char marker[]="@sl-relay:";
    constexpr char prefix[]="SL RELAY - ";
    if(requested.rfind(marker,0)!=0)return candidate==requested||requested.empty()?2:0;
    auto wanted=requested.substr(sizeof(marker)-1);
    auto label=candidate.rfind(prefix,0)==0?candidate:sourceShort(candidate);
    if(wanted.empty()||label.rfind(prefix,0)!=0)return 0;
    auto actual=label.substr(sizeof(prefix)-1);
    if(actual==wanted)return 2;
    // Do not match different full NDI identities by a common short label.
    if((wanted.find(" (")==std::string::npos||actual.find(" (")==std::string::npos)&&sourceShort(actual)==sourceShort(wanted))return 1;
    return 0;
}
}
