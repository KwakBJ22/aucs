-- 인천 행정구역 개편(2026.7.1: 중구 · 동구 → 제물포구 · 영종구, 서구 → 서해구 · 검단구) 뒤에도 법원은 옛 동 코드(2826011300 서구 마전동 등)를
-- 주고 주소도 「인천광역시 서구 마전동」이라 ref.region_code_for 가 새 코드를 못 찾고 옛 코드를 그대로 썼음 → 같은 단지 실거래 ·
-- 주변 시세 · 땅값이 모두 비었음(12/3 무작위 검증 인천 2026타경502561 마전동 현대아파트 — 진행 인천 물건 약 560건).
-- 고침: 시군구 이름으로 못 찾으면 같은 시도에서 동 이름으로(하나면 그것, 여럿이면 가까운 물건 위치로) — 옛 코드가 표에 없을 때만 이 길로 옴.
create or replace function ref.region_code_for(p_court text, p_address text, p_lon double precision default null, p_lat double precision default null)
 returns text
 language plpgsql
 stable
as $function$
declare
  v_addr text := btrim(coalesce(p_address, ''));
  v_sido text := split_part(btrim(coalesce(p_address, '')), ' ', 1);
  v_city text := split_part(btrim(coalesce(p_address, '')), ' ', 2);
  v_pt geography := case when p_lon is null or p_lat is null then null
                         else st_setsrid(st_makepoint(p_lon, p_lat), 4326)::geography end;
  v_dong text;
  v_new text;
  v_code text;
  v_n int := 0;
  v_cands text[];
begin
  if p_court is not null and exists (
    select 1 from ref.regions where region_code = p_court and level = 'dong'
  ) then
    return p_court;
  end if;
  if v_addr = '' then
    return p_court;
  end if;
  v_dong := substring(v_addr from '\(([가-힣][가-힣0-9]*(?:동|가|읍|면))[,)[:space:]]');
  if v_dong is null then
    v_dong := substring(v_addr from '[[:space:]]([가-힣][가-힣0-9]*(?:동|가|읍|면))(?:[[:space:]]|$)');
  end if;

  if v_dong is not null then
    select a.new_name into v_new from ref.dong_alias a
     where a.sido = v_sido and a.city = v_city and a.old_name = v_dong;
    if v_new is not null then
      select array_agg(region_code), count(*) into v_cands, v_n
        from ref.regions r
       where r.level = 'dong' and r.sido = v_sido and r.eupmyeondong = v_new
         and split_part(r.sigungu, ' ', 1) = v_city;
      if v_n = 1 then
        return v_cands[1];
      end if;
    end if;
    select array_agg(region_code), count(*) into v_cands, v_n
      from ref.regions r
     where r.level = 'dong' and r.sido = v_sido and r.eupmyeondong = v_dong
       and v_addr like r.sido || ' ' || r.sigungu || ' %';
    if v_n <> 1 then
      select array_agg(region_code), count(*) into v_cands, v_n
        from ref.regions r
       where r.level = 'dong' and r.sido = v_sido and r.eupmyeondong = v_dong
         and position(' ' in r.sigungu) > 0
         and v_addr like r.sido || ' ' || split_part(r.sigungu, ' ', 1) || ' %';
    end if;
    if v_n = 0 then
      -- 12/3: 구 이름이 바뀐 곳(인천 서구 → 서해구 · 검단구 등) — 같은 시도에서 동 이름으로
      select array_agg(region_code), count(*) into v_cands, v_n
        from ref.regions r
       where r.level = 'dong' and r.sido = v_sido and r.eupmyeondong = v_dong;
    end if;
    if v_n = 1 then
      v_code := v_cands[1];
    elsif v_n > 1 and v_pt is not null then
      select c into v_code
        from unnest(v_cands) c
       order by (select min(i.geom <-> v_pt) from core.items i where i.region_code = c and i.geom is not null) nulls last
       limit 1;
    end if;
  end if;

  if v_code is null and v_pt is not null then
    select i.region_code into v_code
      from core.items i
      join ref.regions r on r.region_code = i.region_code and r.level = 'dong'
     where i.geom is not null and st_dwithin(i.geom, v_pt, 1000)
       and r.sido = v_sido and split_part(r.sigungu, ' ', 1) = v_city
     order by i.geom <-> v_pt
     limit 1;
  end if;

  if v_code is null then
    return p_court;
  end if;
  if p_court ~ '^[0-9]{10}$' and left(p_court, 8) = left(v_code, 8) then
    return p_court;
  end if;
  return v_code;
end;
$function$;

-- 이미 들어온 인천 물건(옛 코드 그대로)을 새 코드로 — 법원 원래 값은 region_code_court 에 그대로
update core.items i
   set region_code = ref.region_code_for(i.region_code_court, i.address,
                                         st_x(i.geom::geometry), st_y(i.geom::geometry))
 where i.sido = '인천광역시'
   and i.region_code is not null
   and not exists (select 1 from ref.regions r where r.region_code = i.region_code and r.level = 'dong');
