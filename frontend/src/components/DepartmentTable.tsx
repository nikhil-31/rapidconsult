import React, {useEffect, useState} from 'react';
import {Table, Button, Avatar, Typography, Space, Spin, Tooltip, Popconfirm, message} from 'antd';
import {EditOutlined, DeleteOutlined, PlusOutlined} from '@ant-design/icons';
import {Department} from '../models/Department';
import {deleteDepartment, getDepartments} from "../api/services";
import {getApiErrorMessage, parseApiError} from "../utils/apiErrors";

const {Title} = Typography;

interface DepartmentTableProps {
    selectedOrgId: string;
    onEdit: (department: Department) => void;
    onCreate: () => void;
    refresh: number;
}

export default function DepartmentTable({
                                            selectedOrgId,
                                            onEdit,
                                            onCreate,
                                            refresh,
                                        }: DepartmentTableProps) {

    const [departments, setDepartments] = useState<Department[]>([]);
    const [loading, setLoading] = useState(true);
    const [pagination, setPagination] = useState({
        current: 1,
        pageSize: 20,
        total: 0,
    });

    const fetchDepartments = async (page = 1, pageSize = 20): Promise<void> => {
        if (!selectedOrgId) return;

        setLoading(true);
        try {
            const res = await getDepartments(selectedOrgId, page, pageSize);

            setDepartments(res.results);
            setPagination(prev => ({
                ...prev,
                current: page,
                pageSize,
                total: res.count,
            }));
        } catch (error) {
            // The page no longer exists (its last row was deleted): step back.
            if (page > 1 && parseApiError(error).status === 404) {
                return fetchDepartments(page - 1, pageSize);
            }
            console.error("Failed to fetch departments:", error);
            message.error("Failed to load departments");
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        if (selectedOrgId) {
            fetchDepartments(pagination.current, pagination.pageSize);
        }
        // Refetch only when the organization or the refresh counter changes
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [selectedOrgId, refresh]);

    const handleDelete = async (department: Department) => {
        try {
            await deleteDepartment(department.id);
            message.success(`Department "${department.name}" was deleted.`);
            await fetchDepartments(pagination.current, pagination.pageSize);
        } catch (error) {
            console.error("Failed to delete department:", error);
            message.error(getApiErrorMessage(
                error,
                "Failed to delete the department.",
                "Only organization admins can delete departments.",
            ));
        }
    };

    const handleTableChange = (newPagination: any) => {
        fetchDepartments(newPagination.current, newPagination.pageSize);
    };

    const columns = [
        {
            title: 'Name',
            dataIndex: 'name',
            key: 'name',
            ellipsis: true,
        },
        {
            title: 'Location',
            dataIndex: ['location_details', 'name'],
            key: 'location',
            ellipsis: true,
        },
        {
            title: 'Picture',
            dataIndex: 'display_picture',
            key: 'display_picture',
            render: (url: string | null) =>
                url ? (
                    <Tooltip title="Department Image">
                        <Avatar src={url} size={40}/>
                    </Tooltip>
                ) : (
                    '—'
                ),
        },
        {
            title: 'Actions',
            key: 'actions',
            align: 'right' as const,
            render: (_: any, record: Department) => (
                <Space>
                    <Tooltip title="Edit">
                        <Button
                            icon={<EditOutlined/>}
                            type="text"
                            onClick={() => onEdit(record)}
                        />
                    </Tooltip>
                    <Tooltip title="Delete">
                        <Popconfirm
                            title={`Delete department "${record.name}"?`}
                            description="Its units, their memberships and shifts are deleted with it."
                            onConfirm={() => handleDelete(record)}
                            okText="Delete"
                            okButtonProps={{danger: true}}
                            cancelText="Cancel"
                        >
                            <Button
                                icon={<DeleteOutlined/>}
                                type="text"
                                danger
                                aria-label={`Delete department ${record.name}`}
                            />
                        </Popconfirm>
                    </Tooltip>
                </Space>
            ),
        },
    ];

    if (!selectedOrgId) {
        return <p style={{color: '#999'}}>Please select an organization.</p>;
    }

    return (
        <div style={{marginTop: 24}}>
            <div style={{display: 'flex', justifyContent: 'space-between', marginBottom: 16}}>
                <Title level={4} style={{margin: 0}}>
                    Departments
                </Title>
                <Button
                    type="primary"
                    icon={<PlusOutlined/>}
                    danger
                    onClick={onCreate}
                >
                    Create Department
                </Button>
            </div>

            {loading ? (
                <div style={{textAlign: 'center', padding: '2rem'}}>
                    <Spin size="large"/>
                </div>
            ) : (
                <Table
                    columns={columns}
                    dataSource={departments}
                    rowKey="id"
                    bordered
                    size="middle"
                    loading={loading}
                    pagination={{
                        current: pagination.current,
                        pageSize: pagination.pageSize,
                        total: pagination.total,
                        showSizeChanger: true,
                        showTotal: (total) => `Total ${total} departments`,
                    }}
                    onChange={handleTableChange}
                />
            )}
        </div>
    );
}
