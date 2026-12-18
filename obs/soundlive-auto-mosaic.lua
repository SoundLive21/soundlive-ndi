obs = obslua
local scene_name = "SoundLive Mosaic"
local gap = 8
local auto = true
local ndi_only = true
local signature = ""
local discover, labels, tally, focus = true, true, true, ""
local prefix = "SL Mosaic | "
local ticks = 0

local function ndi_name(s)
    local d=obs.obs_source_get_settings(s)
    local n=obs.obs_data_get_string(d,"ndi_source_name")
    obs.obs_data_release(d)
    return n
end
local function discover_sources(scene,items)
    local present={}
    for _,it in ipairs(items or {}) do
        local s=obs.obs_sceneitem_get_source(it)
        if obs.obs_source_get_id(s)=="ndi_source" then present[ndi_name(s)]=true end
    end
    local props=obs.obs_get_source_properties("ndi_source")
    if not props then return end
    local p=obs.obs_properties_get(props,"ndi_source_name")
    if p then
        for i=0,obs.obs_property_list_item_count(p)-1 do
            local name=obs.obs_property_list_item_string(p,i)
            if name and name~="" and not present[name] then
                local d=obs.obs_data_create()
                obs.obs_data_set_string(d,"ndi_source_name",name)
                obs.obs_data_set_int(d,"ndi_bw_mode",1)
                local s=obs.obs_source_create_private("ndi_source",prefix..name,d)
                obs.obs_data_release(d)
                if s then
                    obs.obs_source_set_muted(s,true)
                    obs.obs_scene_add(scene,s)
                    obs.obs_source_release(s)
                    present[name]=true
                end
            end
        end
    end
    obs.obs_properties_destroy(props)
end
local function collect(source,set,depth)
    if not source or depth>16 then return end
    if obs.obs_source_get_id(source)=="ndi_source" then set[ndi_name(source)]=true; return end
    local scene=obs.obs_scene_from_source(source)
    if not scene then return end
    local items=obs.obs_scene_enum_items(scene)
    for _,it in ipairs(items or {}) do
        if obs.obs_sceneitem_visible(it) then collect(obs.obs_sceneitem_get_source(it),set,depth+1) end
    end
    if items then obs.sceneitem_list_release(items) end
end
local function tally_sets()
    local a,b={},{}
    local s=obs.obs_frontend_get_current_scene()
    if s then
        if obs.obs_source_get_name(s)~=scene_name then collect(s,a,0) end
        obs.obs_source_release(s)
    end
    if obs.obs_frontend_preview_program_mode_active() then
        s=obs.obs_frontend_get_current_preview_scene()
        if s then
            if obs.obs_source_get_name(s)~=scene_name then collect(s,b,0) end
            obs.obs_source_release(s)
        end
    end
    return a,b
end
local function overlay(scene,id,kind,settings,x,y,w,h)
    local name=prefix..id.." | "..kind
    local it=obs.obs_scene_find_source(scene,name)
    local s
    if it then s=obs.obs_sceneitem_get_source(it); obs.obs_source_update(s,settings)
    else
        local typ=kind=="label" and (obs.obs_get_source_output_flags("text_ft2_source_v2")~=0 and "text_ft2_source_v2" or "text_gdiplus") or "color_source_v3"
        s=obs.obs_source_create_private(typ,name,settings)
        if not s then return end
        it=obs.obs_scene_add(scene,s)
        obs.obs_source_release(s)
    end
    local pos=obs.vec2(); pos.x=x; pos.y=y
    obs.obs_sceneitem_set_alignment(it,5)
    obs.obs_sceneitem_set_pos(it,pos)
    obs.obs_sceneitem_set_visible(it,true)
    obs.obs_sceneitem_set_order(it,obs.OBS_ORDER_MOVE_TOP)
end
local function decorate(scene,v,x,y,w,h,color)
    local id=tostring(obs.obs_sceneitem_get_id(v.item))
    if tally then
        for i,r in ipairs({{x,y,w,4},{x,y+h-4,w,4},{x,y,4,h},{x+w-4,y,4,h}}) do
            local d=obs.obs_data_create()
            obs.obs_data_set_int(d,"color",color)
            obs.obs_data_set_int(d,"width",math.max(1,math.floor(r[3])))
            obs.obs_data_set_int(d,"height",math.max(1,math.floor(r[4])))
            overlay(scene,id,"border"..i,d,r[1],r[2],r[3],r[4])
            obs.obs_data_release(d)
        end
    end
    if labels then
        local d=obs.obs_data_create()
        obs.obs_data_set_string(d,"text",v.name)
        obs.obs_data_set_int(d,"color",4294967295)
        local font=obs.obs_data_create()
        obs.obs_data_set_string(font,"face","Arial")
        obs.obs_data_set_int(font,"size",20)
        obs.obs_data_set_obj(d,"font",font)
        obs.obs_data_release(font)
        obs.obs_data_set_bool(d,"outline",true)
        overlay(scene,id,"label",d,x+8,y+8,w,h)
        obs.obs_data_release(d)
    end
end

local function layout(force)
    local source = obs.obs_get_source_by_name(scene_name)
    if source == nil then return end
    local scene = obs.obs_scene_from_source(source)
    if scene == nil then obs.obs_source_release(source); return end
    local items = obs.obs_scene_enum_items(scene)
    ticks=ticks+1
    if discover and (force or ticks%5==1) then
        discover_sources(scene,items)
        if items then obs.sceneitem_list_release(items) end
        items=obs.obs_scene_enum_items(scene)
    end
    local program,preview=tally_sets()
    local list, keys = {}, {}
    local video = obs.obs_video_info()
    if not obs.obs_get_video_info(video) then
        if items then obs.sceneitem_list_release(items) end
        obs.obs_source_release(source); return
    end
    local w,h = video.base_width,video.base_height
    for _,item in ipairs(items or {}) do
        local s = obs.obs_sceneitem_get_source(item)
        local id = obs.obs_source_get_id(s) or ""
        if obs.obs_sceneitem_visible(item) and not string.find(obs.obs_source_get_name(s),prefix,1,true) or (obs.obs_sceneitem_visible(item) and id=="ndi_source") then
        if (not ndi_only or id=="ndi_source") then
            local sw,sh = obs.obs_source_get_width(s),obs.obs_source_get_height(s)
            if sw > 0 and sh > 0 then
                local name=id=="ndi_source" and ndi_name(s) or obs.obs_source_get_name(s)
                local color=program[name] and 4278190335 or preview[name] and 4278255360 or 4286611584
                table.insert(list,{item=item,w=sw,h=sh,name=name,color=color})
                table.insert(keys,tostring(obs.obs_sceneitem_get_id(item))..":"..sw..":"..sh..":"..name..":"..color)
            end
        end
    end
    end
    local sig = scene_name..":"..w..":"..h..":"..gap..":"..table.concat(keys,",")
    if force or sig ~= signature then
        for _,it in ipairs(items or {}) do
            local src=obs.obs_sceneitem_get_source(it)
            if obs.obs_source_get_id(src)~="ndi_source" and string.find(obs.obs_source_get_name(src),prefix,1,true)==1 then obs.obs_sceneitem_remove(it) end
        end
        signature = sig
        local n = #list
        local selected=nil
        for i,v in ipairs(list) do if v.name==focus then selected=i; break end end
        if selected and n>1 then local v=table.remove(list,selected); table.insert(list,1,v) end
        if n > 0 then
            local cols = math.ceil(math.sqrt(n))
            local rows = math.ceil(n/cols)
            local g = math.min(gap,w/(cols+1)/2,h/(rows+1)/2)
            local cw = (w-g*(cols+1))/cols
            local ch = (h-g*(rows+1))/rows
            for i,v in ipairs(list) do
                local row = math.floor((i-1)/cols)
                local col = (i-1)%cols
                local count = math.min(cols,n-row*cols)
                local x = (w-count*cw-(count-1)*g)/2+col*(cw+g)
                local y = g+row*(ch+g)
                local pos,scale,bounds = obs.vec2(),obs.vec2(),obs.vec2()
                local tw,th=cw,ch
                if selected and n>1 then
                    if i==1 then x=g;y=g;tw=w*0.68-2*g;th=h-2*g
                    else x=w*0.68;y=g+(i-2)*(h-g)/(n-1);tw=w*0.32-g;th=(h-g)/(n-1)-g end
                end
                local factor = math.min(tw/v.w,th/v.h)
                pos.x=x+(tw-v.w*factor)/2; pos.y=y+(th-v.h*factor)/2
                scale.x=factor; scale.y=factor
                obs.obs_sceneitem_set_bounds_type(v.item,obs.OBS_BOUNDS_NONE)
                obs.obs_sceneitem_set_alignment(v.item,5)
                obs.obs_sceneitem_set_rot(v.item,0)
                local crop=obs.obs_sceneitem_crop()
                crop.left=0; crop.right=0; crop.top=0; crop.bottom=0
                obs.obs_sceneitem_set_crop(v.item,crop)
                obs.obs_sceneitem_set_scale(v.item,scale)
                obs.obs_sceneitem_set_pos(v.item,pos)
                decorate(scene,v,pos.x,pos.y,v.w*factor,v.h*factor,v.color)
            end
        end
    end
    if items then obs.sceneitem_list_release(items) end
    obs.obs_source_release(source)
end
local function tick() if auto then layout(false) end end
local function apply() layout(true); return true end
function script_description()
    return "SoundLive Auto Mosaic - grille automatique des sources visibles dans une scene dediee. Ajouter les sources NDI existantes par reference. Ne modifie que leurs transformations dans cette scene."
end
function script_defaults(s)
    obs.obs_data_set_default_string(s,"scene","SoundLive Mosaic")
    obs.obs_data_set_default_int(s,"gap",8)
    obs.obs_data_set_default_bool(s,"auto",true)
    obs.obs_data_set_default_bool(s,"ndi_only",true)
    obs.obs_data_set_default_bool(s,"discover",true)
    obs.obs_data_set_default_bool(s,"labels",true)
    obs.obs_data_set_default_bool(s,"tally",true)
end
function script_properties()
    local p=obs.obs_properties_create()
    obs.obs_properties_add_text(p,"scene","Scene mosaique",obs.OBS_TEXT_DEFAULT)
    obs.obs_properties_add_int(p,"gap","Espacement (px)",0,100,1)
    obs.obs_properties_add_bool(p,"auto","Disposition automatique")
    obs.obs_properties_add_bool(p,"ndi_only","Sources NDI uniquement")
    obs.obs_properties_add_bool(p,"discover","Decouverte NDI automatique")
    obs.obs_properties_add_bool(p,"labels","Noms des cameras")
    obs.obs_properties_add_bool(p,"tally","Bordures TALLY")
    obs.obs_properties_add_text(p,"focus","Camera principale (nom NDI exact, vide = grille)",obs.OBS_TEXT_DEFAULT)
    obs.obs_properties_add_button(p,"apply","Recalculer maintenant",apply)
    return p
end
function script_update(s)
    scene_name=obs.obs_data_get_string(s,"scene")
    gap=obs.obs_data_get_int(s,"gap")
    auto=obs.obs_data_get_bool(s,"auto")
    ndi_only=obs.obs_data_get_bool(s,"ndi_only")
    discover=obs.obs_data_get_bool(s,"discover")
    labels=obs.obs_data_get_bool(s,"labels")
    tally=obs.obs_data_get_bool(s,"tally")
    focus=obs.obs_data_get_string(s,"focus")
    signature=""
end
function script_load(s) obs.timer_add(tick,1000) end
function script_unload() obs.timer_remove(tick) end
