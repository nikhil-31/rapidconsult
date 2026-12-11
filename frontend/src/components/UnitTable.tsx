import React, {useEffect, useState} from 'react';
import {Table, Button, Avatar, Space, Typography, message, Tooltip, Popconfirm, Row, Col} from 'antd';
import {EditOutlined, DeleteOutlined, PlusOutlined} from '@ant-design/icons';
import {Unit} from '../models/Unit';
import {deleteUnit, getUnits} from "../api/services";
import {getApiErrorMessage, parseApiError} from "../utils/apiErrors";

const {Title} = Typography;

interface UnitTableProps {
    selectedOrgId: string;
    onCreate: () => void;
    onEdit: (unit: Unit) => void;
    refresh: number;
}

export default function UnitTable({selectedOrgId, onCreate, onEdit, refresh,}: UnitTableProps) {

    const [units, setUnits] = useState<Unit[]>([]);
    const [loading, setLoading] = useState(true);
    const [pagination, setPagination] = useState({current: 1, pageSize: 20, total: 0});

    const fetchUnits = async (page = 1, pageSize = 20): Promise<void> => {
        if (!selectedOrgId) return;

        setLoading(true);
        try {
            const res = await getUnits(selectedOrgId, page, pageSize);

            setUnits(res.results);
            setPagination(prev => ({
                ...prev,
                current: page,
                pageSize,
                total: res.count,
            }));
        } catch (error) {
            // The page no longer exists (its last row was deleted): step back.
            if (page > 1 && parseApiError(error).status === 404) {
                return fetchUnits(page - 1, pageSize);
            }
            console.error("Failed to fetch units:", error);
            message.error("Failed to load units");
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        fetchUnits(1, pagination.pageSize);
        // Refetch only when the organization or the refresh counter changes
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [selectedOrgId, refresh]);

    const handleTableChange = (newPagination: any) => {
        fetchUnits(newPagination.current, newPagination.pageSize);
    };

    const handleDelete = async (unit: Unit) => {
        try {
            await deleteUnit(unit.id);
            message.success(`Unit "${unit.name}" was deleted.`);
            await fetchUnits(pagination.current, pagination.pageSize);
        } catch (error) {
            console.error("Failed to delete unit:", error);
            message.error(getApiErrorMessage(
                error,
                "Failed to delete the unit.",
                "Only organization admins can delete units.",
            ));
        }
    };

    const columns = [
        {
            title: 'Name',
            dataIndex: 'name',
            key: 'name',
            ellipsis: true,
            render: (text: string) => text || '—',
        },
        {
            title: 'Department',
            key: 'department',
            ellipsis: true,
            render: (_: any, record: Unit) => record.department?.name || '—',
        },
        {
            title: 'Location',
            key: 'location',
            ellipsis: true,
            render: (_: any, record: Unit) => record.department?.location_details?.name || '—',
        },
        {
            title: 'Members',
            key: 'members',
            align: 'center' as const,
            render: (_: any, record: Unit) => record.members?.length || 0,
        },
        {
            title: 'Picture',
            key: 'display_picture',
            align: 'center' as const,
            render: (_: any, record: Unit) =>
                record.display_picture ? (
                    <Avatar src={record.display_picture} shape="circle" size={40}/>
                ) : (
                    '—'
                ),
        },
        {
            title: 'Actions',
            key: 'actions',
            align: 'right' as const,
            render: (_: any, record: Unit) => (
                <Space>
                    <Tooltip title="Edit">
                        <Button
                            type="text"
                            icon={<EditOutlined/>}
                            onClick={() => onEdit(record)}
                        />
                    </Tooltip>
                    <Tooltip title="Delete">
                        <Popconfirm
                            title={`Delete unit "${record.name}"?`}
                            description="Its memberships and shifts are deleted with it."
                            onConfirm={() => handleDelete(record)}
                            okText="Delete"
                            okButtonProps={{danger: true}}
                            cancelText="Cancel"
                        >
                            <Button
                                type="text"
                                danger
                                icon={<DeleteOutlined/>}
                                aria-label={`Delete unit ${record.name}`}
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
            <Row justify="space-between" align="middle" style={{marginBottom: 16}}>
                <Col>
                    <Title level={4} style={{margin: 0}}>
                        Units
                    </Title>
                </Col>
                <Col>
                    <Button type="primary" danger icon={<PlusOutlined/>} onClick={onCreate}>
                        Create Unit
                    </Button>
                </Col>
            </Row>

            <Table
                rowKey="id"
                columns={columns}
                dataSource={units}
                loading={loading}
                bordered
                size="middle"
                pagination={{
                    current: pagination.current,
                    pageSize: pagination.pageSize,
                    total: pagination.total,
                    showSizeChanger: true,
                    showTotal: (total) => `Total ${total} units`,
                }}
                onChange={handleTableChange}
            />
        </div>
    );
}
