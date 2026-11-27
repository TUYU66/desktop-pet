package com.xiaozhi.modules.user.dao;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.xiaozhi.modules.user.entity.UserEntity;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Select;

@Mapper
public interface UserDao extends BaseMapper<UserEntity> {
    @Select("SELECT id FROM sys_user WHERE id = #{id} FOR UPDATE")
    Long lockForPetConfig(long id);
}
