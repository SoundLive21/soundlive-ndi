#pragma once
#include <QString>
#include <QStringList>

namespace sl {
// Prefer the exact NDI identity stored by OBS. Legacy short names may be
// resolved to a unique discovery result, but never guess between two hosts.
inline QString resolveCameraName(const QString &configured,const QStringList &discovered,
                                 const QString &previous={})
{
    if(discovered.contains(configured))return configured;
    QStringList exact,shortName;
    for(const auto &name:discovered){
        if(name.compare(configured,Qt::CaseInsensitive)==0)exact<<name;
        if(!configured.contains(" (")&&name.endsWith(QString(" (")+configured+")",Qt::CaseInsensitive))
            shortName<<name;
    }
    exact.removeDuplicates();shortName.removeDuplicates();
    if(exact.size()==1)return exact.first();
    if(shortName.size()==1)return shortName.first();
    if(!previous.isEmpty()&&((exact.contains(previous)||shortName.contains(previous))||
                               (exact.isEmpty()&&shortName.isEmpty())))return previous;
    return configured;
}
}
