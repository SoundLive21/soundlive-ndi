obs = obslua
local scene_name = "SoundLive Mosaic"
local gap = 8
local auto = true
local ndi_only = true
local signature = ""

local function layout(force)
    local source = obs.obs_get_source_by_name(scene_name)
    if source == nil then return end
    local scene = obs.obs_scene_from_source(source)
    if scene == nil then obs.obs_source_release(source); return end
    local items = obs.obs_scene_enum_items(scene)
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
        if obs.obs_sceneitem_visible(item) and (not ndi_only or string.find(string.lower(id),"ndi",1,true)) then
            local sw,sh = obs.obs_source_get_width(s),obs.obs_source_get_height(s)
            if sw > 0 and sh > 0 then
                table.insert(list,{item=item,w=sw,h=sh})
                table.insert(keys,tostring(obs.obs_sceneitem_get_id(item))..":"..sw..":"..sh)
            end
        end
    end
    local sig = scene_name..":"..w..":"..h..":"..gap..":"..table.concat(keys,",")
    if force or sig ~= signature then
        signature = sig
        local n = #list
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
                local factor = math.min(cw/v.w,ch/v.h)
                pos.x=x+(cw-v.w*factor)/2; pos.y=y+(ch-v.h*factor)/2
                scale.x=factor; scale.y=factor
                obs.obs_sceneitem_set_bounds_type(v.item,obs.OBS_BOUNDS_NONE)
                obs.obs_sceneitem_set_alignment(v.item,5)
                obs.obs_sceneitem_set_rot(v.item,0)
                local crop=obs.obs_sceneitem_crop()
                crop.left=0; crop.right=0; crop.top=0; crop.bottom=0
                obs.obs_sceneitem_set_crop(v.item,crop)
                obs.obs_sceneitem_set_scale(v.item,scale)
                obs.obs_sceneitem_set_pos(v.item,pos)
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
end
function script_properties()
    local p=obs.obs_properties_create()
    obs.obs_properties_add_text(p,"scene","Scene mosaique",obs.OBS_TEXT_DEFAULT)
    obs.obs_properties_add_int(p,"gap","Espacement (px)",0,100,1)
    obs.obs_properties_add_bool(p,"auto","Disposition automatique")
    obs.obs_properties_add_bool(p,"ndi_only","Sources NDI uniquement")
    obs.obs_properties_add_button(p,"apply","Recalculer maintenant",apply)
    return p
end
function script_update(s)
    scene_name=obs.obs_data_get_string(s,"scene")
    gap=obs.obs_data_get_int(s,"gap")
    auto=obs.obs_data_get_bool(s,"auto")
    ndi_only=obs.obs_data_get_bool(s,"ndi_only")
    signature=""
end
function script_load(s) obs.timer_add(tick,1000) end
function script_unload() obs.timer_remove(tick) end
