-- 0111 (1/2): 동 번호가 다른 동으로 붙던 것(B000251-2026타경25-2 하남 망월동 836 → 상산곡동 4145010500).
-- 원인: ref.region_code_for 가 법원 코드가 법정동 표에 있으면 동 이름을 안 맞대고 그대로 돌려줌(맨 앞 if).
-- 고침: 그 가지에서 주소의 동 이름을 맞댐. 같은 시군구에 그 이름의 동이 딱 하나일 때만 바꿈(없으면 법원 코드 — 이름이 바뀐 곳).
--   지번 주소(시군구 바로 뒤의 이름)는 바꿈. 도로명 괄호 안 동은 틀린 것도 있어(「개포동, 은마아파트」= 대치동)
--   좌표가 그 동의 지번 주소 물건에 더 가까울 때만. 「가동 · 별동 · 씨동」 같은 건물 동은 표에 없는 이름이라 안 걸림.
--   읍면리(ref.ri_code_for)는 그대로. 지우는 자료 없음, 법원 원래 값은 region_code_court 에 있음.

create or replace function ref.dong_code_of(p_court text, p_address text, p_lon double precision default null, p_lat double precision default null)
 returns text
 language plpgsql
 stable
as $function$
declare
  v_addr text := btrim(coalesce(p_address, ''));
  v_sido text := split_part(btrim(coalesce(p_address, '')), ' ', 1);
  v_cur text;      -- 법원 코드의 동 이름
  v_dong text;     -- 주소의 동 이름
  v_road boolean := false;
  v_code text;
  v_n int;
  v_pt geography := case when p_lon is null or p_lat is null then null
                         else st_setsrid(st_makepoint(p_lon, p_lat), 4326)::geography end;
  d_new double precision;
  d_cur double precision;
begin
  select eupmyeondong into v_cur from ref.regions where region_code = p_court and level = 'dong';
  if not found then
    return p_court;
  end if;
  v_dong := substring(v_addr from '^[^ ]+ +(?:[가-힣]+(?:시|군) +)?(?:[가-힣]+구 +)?([가-힣][가-힣0-9]*(?:동|가|읍|면))(?:[ ,]|$)');
  if v_dong is null then
    v_dong := substring(v_addr from '\(([가-힣][가-힣0-9]*(?:동|가|읍|면))[,)[:space:]]');
    v_road := true;
  end if;
  if v_dong is null or v_dong = v_cur then
    return p_court;
  end if;
  select min(region_code), count(*) into v_code, v_n
    from ref.regions r
   where r.level = 'dong' and r.sido = v_sido and r.eupmyeondong = v_dong
     and v_addr like r.sido || ' ' || r.sigungu || ' %';
  if v_n = 0 then
    -- 구가 새로 생긴 시(화성 등): 주소엔 「화성시 기산동」, 표엔 「화성시 병점구 기산동」
    select min(region_code), count(*) into v_code, v_n
      from ref.regions r
     where r.level = 'dong' and r.sido = v_sido and r.eupmyeondong = v_dong
       and position(' ' in r.sigungu) > 0
       and v_addr like r.sido || ' ' || split_part(r.sigungu, ' ', 1) || ' %';
  end if;
  if v_n <> 1 then
    return p_court;
  end if;
  if v_road then
    if v_pt is null then
      return p_court;
    end if;
    select min(st_distance(i.geom, v_pt)) into d_new from core.items i
     where i.region_code = v_code and i.geom is not null and position(' ' || v_dong || ' ' in i.address) > 0;
    select min(st_distance(i.geom, v_pt)) into d_cur from core.items i
     where i.region_code = p_court and i.geom is not null and position(' ' || v_cur || ' ' in i.address) > 0;
    if d_new is null or d_cur is null or d_new >= d_cur then
      return p_court;
    end if;
  end if;
  return v_code;
end;
$function$;

comment on function ref.dong_code_of(text, text, double precision, double precision) is
  '법원 코드의 동 이름이 주소의 동 이름과 다르고 같은 시군구에 그 동이 하나면 그 코드(도로명 괄호 동은 좌표가 더 가까울 때만, 0111)';

-- 0110 의 함수에서 맨 앞 가지만 바뀜(본문은 그대로 옮기지 않고 앞에서 감쌈)
alter function ref.region_code_for(text, text, double precision, double precision) rename to region_code_for_0110;

create or replace function ref.region_code_for(p_court text, p_address text, p_lon double precision default null, p_lat double precision default null)
 returns text
 language sql
 stable
as $$
  select case
    when exists (select 1 from ref.regions where region_code = p_court and level = 'dong')
      then ref.ri_code_for(ref.dong_code_of(p_court, btrim(coalesce(p_address, '')), p_lon, p_lat), btrim(coalesce(p_address, '')))
    else ref.region_code_for_0110(p_court, p_address, p_lon, p_lat)
  end
$$;

-- 기존 줄: 법원 코드가 표에 있던 것만 다시 계산. 물건은 두 번 — 첫 번째에 지번 주소가 제 동으로 가야
-- 도로명 괄호 동을 견줄 기준(그 동의 지번 주소 물건)이 생김. updated_at → 다음 분석이 다시 봄
do $$
begin
  for k in 1..2 loop
    update core.items i set region_code = x.new, updated_at = now()
      from (select item_id, ref.region_code_for(region_code_court, address, st_x(geom::geometry), st_y(geom::geometry)) as new
              from core.items
             where region_code_court in (select region_code from ref.regions where level = 'dong')) x
     where x.item_id = i.item_id and i.region_code is distinct from x.new;
  end loop;
end $$;

-- 매각결과는 좌표가 없어 지번 주소만(저장할 때와 같음)
update core.sale_results s set region_code = ref.region_code_for(s.region_code_court, s.address)
 where s.region_code_court in (select region_code from ref.regions where level = 'dong')
   and s.region_code is distinct from ref.region_code_for(s.region_code_court, s.address);
