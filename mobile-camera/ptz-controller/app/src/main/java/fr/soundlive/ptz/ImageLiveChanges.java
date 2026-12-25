package fr.soundlive.ptz;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.Map;

/** Desired values and last acknowledged VISCA values, confined to the UI thread. */
final class ImageLiveChanges {
 private final Map<Integer,Integer> desired=new LinkedHashMap<>();
 private final Map<Integer,Integer> confirmed=new LinkedHashMap<>();

 void add(int id,int value){desired.put(id,value);confirmed.put(id,value);}
 void remove(int id){desired.remove(id);confirmed.remove(id);}
 boolean change(int id,int value){
  Integer old=desired.get(id);
  if(old==null||old==value||!enabled(id))return false;
  desired.put(id,value);return true;
 }
 boolean enabled(int id){
  boolean manual=desired.getOrDefault(1,0)==1;
  if(id==2||id==3)return manual;
  if(id==4||id==5)return !manual;
  if(id==7)return desired.getOrDefault(6,1)==1;
  return true;
 }
 int[][] pending(){
  boolean enteringManual=desired.getOrDefault(1,0)==1&&confirmed.getOrDefault(1,0)!=1;
  ArrayList<int[]> changes=new ArrayList<>();
  for(Map.Entry<Integer,Integer> entry:desired.entrySet()){
   int id=entry.getKey(),value=entry.getValue();
   if(enabled(id)&&(!entry.getValue().equals(confirmed.get(id))||enteringManual&&(id==2||id==3)))changes.add(new int[]{id,value});
  }
  return changes.toArray(new int[0][]);
 }
 void confirm(int[][] pairs){
  for(int[] p:pairs)confirmed.put(p[0],p[1]);
  // The camera automatically releases locks in incompatible modes.
  if(confirmed.getOrDefault(1,0)==1&&confirmed.containsKey(4))confirmed.put(4,0);
  if(confirmed.getOrDefault(6,1)!=1&&confirmed.containsKey(7))confirmed.put(7,0);
 }
}
